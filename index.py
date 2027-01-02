from flask import Flask, render_template, request, redirect, url_for, session, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import os
import re
import uuid
import json
import logging
from datetime import datetime, timezone, timedelta
import psycopg2
from psycopg2.extras import RealDictCursor
from supabase import create_client, Client

app = Flask(__name__)
_preferences_schema_ready = False
SECRET_KEY = os.environ.get('SECRET_KEY')
if not SECRET_KEY:
    raise RuntimeError("SECRET_KEY is not configured in the deployment environment.")
app.secret_key = SECRET_KEY

# Credentials are supplied only through Vercel environment variables.
SUPABASE_URL = os.environ.get('SUPABASE_URL')
SUPABASE_KEY = os.environ.get('SUPABASE_KEY')
supabase: Client | None = create_client(SUPABASE_URL, SUPABASE_KEY) if SUPABASE_URL and SUPABASE_KEY else None

def get_db_connection():
    db_url = os.environ.get('DATABASE_URL')
    if not db_url:
        raise RuntimeError("DATABASE_URL is not configured in the deployment environment.")
    return psycopg2.connect(db_url, cursor_factory=RealDictCursor)

@app.route('/manifest.webmanifest')
def pwa_manifest():
    response = jsonify({
        "id": "/",
        "name": "mengboost — Мессенджер",
        "short_name": "mengboost",
        "description": "Личные сообщения и звонки",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "display_override": ["standalone", "minimal-ui"],
        "orientation": "portrait",
        "background_color": "#03040b",
        "theme_color": "#03040b",
        "icons": [
            {"src": "/static/icon.png", "sizes": "any", "type": "image/png", "purpose": "any maskable"}
        ]
    })
    response.headers["Cache-Control"] = "public, max-age=3600"
    return response

@app.route('/')
def index():
    current_user = session.get('user')
    if not current_user:
        return redirect(url_for('login'))

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("SELECT balance, name, bio, is_admin, avatar_url FROM users WHERE id = %s", (current_user['id'],))
    db_user = cur.fetchone()
    if db_user:
        current_user['balance'] = db_user['balance']
        current_user['name'] = db_user['name']
        current_user['bio'] = db_user['bio']
        current_user['is_admin'] = db_user['is_admin']
        current_user['avatar_url'] = db_user.get('avatar_url', '')

    cur.execute("UPDATE users SET status = 'В сети', last_active = CURRENT_TIMESTAMP WHERE id = %s", (current_user['id'],))

    cur.execute("""
        UPDATE users 
        SET status = 'Не в сети' 
        WHERE status = 'В сети' AND last_active < NOW() - INTERVAL '15 seconds'
    """)
    conn.commit()

    cur.execute("""
        SELECT DISTINCT u.id, u.username, u.name,
            CASE WHEN u.last_active > NOW() - INTERVAL '15 seconds' THEN 'В сети' ELSE 'Не в сети' END AS status,
            u.is_admin, u.avatar_url, u.last_active,
            (SELECT COUNT(*) FROM messages unread
             WHERE unread.sender_id = u.id AND unread.recipient_id = %s
               AND unread.is_read = FALSE AND unread.is_deleted = FALSE) AS unread_count,
            (SELECT last.content FROM messages last
             WHERE ((last.sender_id = u.id AND last.recipient_id = %s)
                 OR (last.sender_id = %s AND last.recipient_id = u.id))
                AND last.is_deleted = FALSE
                AND NOT (%s = ANY(COALESCE(last.deleted_for, ARRAY[]::bigint[])))
              ORDER BY last.id DESC LIMIT 1) AS last_message,
            (SELECT last.file_type FROM messages last
              WHERE ((last.sender_id = u.id AND last.recipient_id = %s)
                 OR (last.sender_id = %s AND last.recipient_id = u.id))
                AND last.is_deleted = FALSE
                AND NOT (%s = ANY(COALESCE(last.deleted_for, ARRAY[]::bigint[])))
              ORDER BY last.id DESC LIMIT 1) AS last_file_type
        FROM users u
        JOIN messages m ON (u.id = m.sender_id OR u.id = m.recipient_id)
        WHERE (m.sender_id = %s OR m.recipient_id = %s) AND u.id != %s
          AND u.id NOT IN (SELECT blocked_id FROM blocks WHERE blocker_id = %s)
          AND %s NOT IN (SELECT blocked_id FROM blocks WHERE blocker_id = u.id)
    """, (current_user['id'],) * 12)
    users = cur.fetchall()

    active_recipient_id = request.args.get('to')
    active_recipient = None
    messages = []
    is_blocked = False

    if active_recipient_id:
        cur.execute("SELECT id, username, name, status, bio, is_admin, avatar_url, last_active FROM users WHERE id = %s", (active_recipient_id,))
        active_recipient = cur.fetchone()

        if active_recipient:
            cur.execute("SELECT * FROM blocks WHERE blocker_id = %s AND blocked_id = %s", (current_user['id'], active_recipient_id))
            if cur.fetchone():
                is_blocked = True

            cur.execute("""
                SELECT * FROM messages 
                WHERE (sender_id = %s AND recipient_id = %s) 
                   OR (sender_id = %s AND recipient_id = %s)
                ORDER BY id ASC
            """, (current_user['id'], active_recipient_id, active_recipient_id, current_user['id']))
            messages = cur.fetchall()
            messages = [msg for msg in messages if not msg.get('is_deleted') and int(current_user['id']) not in (msg.get('deleted_for') or [])]

    cur.close()
    conn.close()

    return render_template(
        'index.html',
        current_user=current_user,
        users=users,
        active_recipient=active_recipient,
        messages=[serialize_message(msg) for msg in messages],
        is_blocked=is_blocked,
        show_welcome=session.pop('show_welcome', False)
    )

@app.route('/api/preferences', methods=['GET', 'POST'])
def api_preferences():
    current_user = session.get('user')
    if not current_user:
        return jsonify({'error': 'Unauthorized'}), 401

    global _preferences_schema_ready
    conn = get_db_connection()
    cur = conn.cursor()
    # Columns are managed by the Supabase migration, not by the web runtime.
    _preferences_schema_ready = True

    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        language = data.get('language')
        sound = data.get('sound')
        allowed_languages = {'ru', 'en', 'zh', 'ko', 'it', 'de', 'ja', 'kk', 'be', 'uk'}
        allowed_sounds = {'tone1', 'tone2', 'tone3', 'tone4', 'tone5', 'off'}
        if language is not None and language not in allowed_languages:
            cur.close()
            conn.close()
            return jsonify({'error': 'Unsupported language'}), 400
        if sound is not None and sound not in allowed_sounds:
            cur.close()
            conn.close()
            return jsonify({'error': 'Unsupported notification sound'}), 400
        if language is not None and sound is not None:
            cur.execute("UPDATE users SET preferred_language = %s, notification_sound = %s WHERE id = %s",
                        (language, sound, current_user['id']))
        elif language is not None:
            cur.execute("UPDATE users SET preferred_language = %s WHERE id = %s",
                        (language, current_user['id']))
        elif sound is not None:
            cur.execute("UPDATE users SET notification_sound = %s WHERE id = %s",
                        (sound, current_user['id']))
        conn.commit()

    cur.execute("SELECT preferred_language, notification_sound FROM users WHERE id = %s",
                (current_user['id'],))
    prefs = cur.fetchone() or {}
    cur.close()
    conn.close()
    return jsonify({
        'language': prefs.get('preferred_language') or 'ru',
        'sound': prefs.get('notification_sound') or 'tone1'
    })


@app.route('/api/chat_list', methods=['GET'])
def api_chat_list():
    current_user = session.get('user')
    if not current_user:
        return jsonify({'error': 'Unauthorized'}), 401

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT DISTINCT u.id, u.username, u.name,
            CASE WHEN u.last_active > NOW() - INTERVAL '15 seconds' THEN 'В сети' ELSE 'Не в сети' END AS status,
            u.avatar_url, u.last_active,
            (SELECT COUNT(*) FROM messages unread
             WHERE unread.sender_id = u.id AND unread.recipient_id = %s
               AND unread.is_read = FALSE AND unread.is_deleted = FALSE) AS unread_count,
            (SELECT last.content FROM messages last
             WHERE ((last.sender_id = u.id AND last.recipient_id = %s)
                 OR (last.sender_id = %s AND last.recipient_id = u.id))
                AND last.is_deleted = FALSE
                AND NOT (%s = ANY(COALESCE(last.deleted_for, ARRAY[]::bigint[])))
              ORDER BY last.id DESC LIMIT 1) AS last_message,
            (SELECT last.file_type FROM messages last
             WHERE ((last.sender_id = u.id AND last.recipient_id = %s)
                 OR (last.sender_id = %s AND last.recipient_id = u.id))
                AND last.is_deleted = FALSE
                AND NOT (%s = ANY(COALESCE(last.deleted_for, ARRAY[]::bigint[])))
              ORDER BY last.id DESC LIMIT 1) AS last_file_type,
            (SELECT last.id FROM messages last
             WHERE ((last.sender_id = u.id AND last.recipient_id = %s)
                 OR (last.sender_id = %s AND last.recipient_id = u.id))
                AND last.is_deleted = FALSE
                AND NOT (%s = ANY(COALESCE(last.deleted_for, ARRAY[]::bigint[])))
              ORDER BY last.id DESC LIMIT 1) AS last_message_id
        FROM users u
        JOIN messages m ON (u.id = m.sender_id OR u.id = m.recipient_id)
        WHERE (m.sender_id = %s OR m.recipient_id = %s) AND u.id != %s
          AND u.id NOT IN (SELECT blocked_id FROM blocks WHERE blocker_id = %s)
          AND %s NOT IN (SELECT blocked_id FROM blocks WHERE blocker_id = u.id)
        ORDER BY last_message_id DESC NULLS LAST
    """, (current_user['id'],) * 15)
    rows = cur.fetchall()
    cur.close()
    conn.close()

    chats = []
    for row in rows:
        last_active = row.get('last_active')
        chats.append({
            'id': row['id'],
            'username': row['username'],
            'name': row['name'],
            'status': row['status'],
            'avatar_url': row.get('avatar_url') or '',
            'last_active': last_active.isoformat() if last_active else None,
            'unread_count': int(row.get('unread_count') or 0),
            'last_message': row.get('last_message') or '',
            'last_file_type': row.get('last_file_type') or 'text',
            'last_message_id': row.get('last_message_id')
        })
    return jsonify({'chats': chats})



@app.route('/api/presence/<int:user_id>', methods=['GET'])
def api_presence(user_id):
    current_user = session.get('user')
    if not current_user:
        return jsonify({'error': 'Unauthorized'}), 401
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT name, (last_active > NOW() - INTERVAL '15 seconds') AS is_online,
                   last_active::text AS last_active
            FROM users WHERE id=%s
        """, (user_id,))
        row = cur.fetchone()
        if not row:
            return jsonify({'error': 'Пользователь не найден'}), 404
        return jsonify({'is_online': bool(row['is_online']), 'last_active': row.get('last_active')})
    finally:
        conn.close()


@app.route('/api/desktop_notifications', methods=['GET'])
def api_desktop_notifications():
    """Unread message feed for the signed-in desktop client; session cookie is required."""
    current_user = session.get('user')
    if not current_user:
        return jsonify({'error': 'Unauthorized'}), 401
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        if request.args.get('baseline') == '1':
            cur.execute("SELECT COALESCE(MAX(id), 0) AS last_id FROM messages WHERE recipient_id=%s",
                        (current_user['id'],))
            row = cur.fetchone() or {}
            return jsonify({'user_id': current_user['id'], 'last_id': int(row.get('last_id') or 0), 'notifications': []})
        since_id = max(0, request.args.get('since_id', 0, type=int))
        cur.execute("""
            SELECT m.id, m.content, m.file_type, m.file_url, m.created_at,
                   u.id AS sender_id, u.username, u.name, u.avatar_url
            FROM messages m
            JOIN users u ON u.id=m.sender_id
            WHERE m.recipient_id=%s AND m.id>%s
              AND m.is_read=FALSE AND m.is_deleted=FALSE
            ORDER BY m.id ASC LIMIT 40
        """, (current_user['id'], since_id))
        rows = cur.fetchall()
        notifications = []
        for row in rows:
            created = row.get('created_at')
            notifications.append({
                'id': int(row['id']),
                'sender_id': int(row['sender_id']),
                'username': row.get('username') or '',
                'name': row.get('name') or row.get('username') or 'Новое сообщение',
                'avatar_url': row.get('avatar_url') or '',
                'content': row.get('content') or '',
                'file_type': row.get('file_type') or 'text',
                'file_url': row.get('file_url') or '',
                'created_at': created.isoformat() if created else None
            })
        return jsonify({'user_id': current_user['id'], 'notifications': notifications})
    finally:
        conn.close()

@app.route('/api/message_visibility', methods=['GET'])
def api_message_visibility():
    current_user = session.get('user')
    if not current_user:
        return jsonify({'error': 'Unauthorized'}), 401
    recipient_id = request.args.get('recipient_id', type=int)
    if not recipient_id:
        return jsonify({'messages': []})
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT id, is_deleted,
                   (%s = ANY(COALESCE(deleted_for, ARRAY[]::bigint[]))) AS hidden_for_me
            FROM messages
            WHERE (sender_id=%s AND recipient_id=%s) OR (sender_id=%s AND recipient_id=%s)
            ORDER BY id DESC LIMIT 300
        """, (current_user['id'], current_user['id'], recipient_id, recipient_id, current_user['id']))
        rows = cur.fetchall()
        return jsonify({'messages': [
            {'id': int(row['id']), 'is_deleted': bool(row['is_deleted']), 'hidden_for_me': bool(row['hidden_for_me'])}
            for row in rows
        ]})
    finally:
        conn.close()


@app.route('/api/message_statuses', methods=['GET'])
def api_message_statuses():
    current_user = session.get('user')
    if not current_user:
        return jsonify({'error': 'Unauthorized'}), 401
    recipient_id = request.args.get('recipient_id', type=int)
    if not recipient_id:
        return jsonify({'messages': []})
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT id, is_read FROM messages
        WHERE sender_id = %s AND recipient_id = %s AND is_deleted = FALSE
        ORDER BY id DESC LIMIT 200
    """, (current_user['id'], recipient_id))
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return jsonify({'messages': [{'id': row['id'], 'is_read': row['is_read']} for row in rows]})


@app.route('/unread_count', methods=['GET'])
def unread_count():
    current_user = session.get('user')
    if not current_user:
        return jsonify({'count': 0})
        
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT COUNT(*) FROM messages 
        WHERE recipient_id = %s AND is_read = FALSE AND is_deleted = FALSE
    """, (current_user['id'],))
    row = cur.fetchone()
    count = row['count'] if row and 'count' in row else 0
    cur.close()
    conn.close()
    
    return jsonify({'count': count})

@app.route('/get_new_messages')
def get_new_messages():
    current_user = session.get('user')
    if not current_user:
        return jsonify({'error': 'Unauthorized'}), 401
    
    recipient_id = request.args.get('recipient_id', type=int)
    last_id = request.args.get('last_id', default=0, type=int)
    current_user_id = current_user['id']
    
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT id, sender_id, recipient_id, content, is_deleted, is_read, file_url, file_type,
               voice_waveform, voice_duration, forwarded_from,
               gift_instance_id::text AS gift_instance_id, gift_title, gift_rarity, gift_accent, gift_issue_number, gift_background, gift_emoji, created_at
        FROM messages
        WHERE is_deleted = FALSE AND id > %s AND ((sender_id = %s AND recipient_id = %s) OR (sender_id = %s AND recipient_id = %s))
          AND NOT (%s = ANY(COALESCE(deleted_for, ARRAY[]::bigint[])))
        ORDER BY id ASC
    """, (last_id, current_user_id, recipient_id, recipient_id, current_user_id, current_user_id))
    new_messages = cur.fetchall()
    cur.close()
    conn.close()
    
    messages_data = [serialize_message(msg) for msg in new_messages]
        
    return jsonify({'messages': messages_data})

def serialize_message(msg):
    created = msg.get('created_at')
    if created is not None and created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    keys = ('id', 'sender_id', 'recipient_id', 'content', 'is_deleted', 'is_read', 'file_url', 'file_type',
            'gift_title', 'gift_rarity', 'gift_accent', 'gift_issue_number', 'gift_background', 'gift_emoji')
    data = {key: msg.get(key) for key in keys}
    data.update(
        created_at=created.isoformat() if created else None,
        voice_waveform=msg.get('voice_waveform') or [],
        voice_duration=float(msg['voice_duration']) if msg.get('voice_duration') is not None else None,
        forwarded_from=msg.get('forwarded_from') or '',
        gift_instance_id=str(msg['gift_instance_id']) if msg.get('gift_instance_id') else None,
    )
    return data


@app.route('/privacy-policy')
def privacy_policy():
    return render_template('privacy_policy.html')

@app.route('/terms')
def terms():
    return render_template('terms.html')

@app.route('/mark_read', methods=['POST'])
def mark_read():
    current_user = session.get('user')
    if not current_user:
        return jsonify({'success': False}), 401
    
    data = request.get_json()
    sender_id = data.get('sender_id')
    
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        UPDATE messages 
        SET is_read = TRUE 
        WHERE sender_id = %s AND recipient_id = %s AND is_read = FALSE
    """, (sender_id, current_user['id']))
    conn.commit()
    cur.close()
    conn.close()
    
    return jsonify({'success': True})

@app.route('/delete_message', methods=['POST'])
def delete_message():
    current_user = session.get('user')
    if not current_user:
        return jsonify({'success': False, 'error': 'Unauthorized'}), 401
    data = request.get_json(silent=True) or {}
    try:
        raw_ids = data.get('msg_ids') or [data.get('msg_id')]
        msg_ids = list(dict.fromkeys(int(value) for value in raw_ids))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'error': 'Некорректное сообщение'}), 400
    if not msg_ids or len(msg_ids) > 100:
        return jsonify({'success': False, 'error': 'Можно удалить от 1 до 100 сообщений за раз'}), 400
    mode = data.get('mode', 'for_me')
    if mode not in ('for_me', 'everyone'):
        return jsonify({'success': False, 'error': 'Некорректный режим удаления'}), 400
    me = int(current_user['id'])
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT id, sender_id, recipient_id FROM messages
            WHERE id = ANY(%s::bigint[]) ORDER BY id FOR UPDATE
        """, (msg_ids,))
        rows = cur.fetchall()
        if len(rows) != len(msg_ids) or any(me not in (int(r['sender_id']), int(r['recipient_id'])) for r in rows):
            conn.rollback()
            return jsonify({'success': False, 'error': 'Сообщение не найдено'}), 404
        if mode == 'everyone':
            if any(int(r['sender_id']) != me for r in rows):
                conn.rollback()
                return jsonify({'success': False, 'error': 'Удалить у всех может только автор сообщения'}), 403
            cur.execute("""
                UPDATE messages
                SET is_deleted=TRUE, content='Сообщение удалено', file_url='',
                    voice_waveform='[]'::jsonb, voice_duration=NULL
                WHERE id = ANY(%s::bigint[])
            """, (msg_ids,))
        else:
            cur.execute("""
                UPDATE messages
                SET deleted_for = array_append(COALESCE(deleted_for, ARRAY[]::bigint[]), %s)
                WHERE id = ANY(%s::bigint[])
                  AND NOT (%s = ANY(COALESCE(deleted_for, ARRAY[]::bigint[])))
            """, (me, msg_ids, me))
        conn.commit()
        return jsonify({'success': True, 'mode': mode, 'msg_ids': msg_ids})
    finally:
        conn.close()


@app.route('/api/messages/forward', methods=['POST'])
def forward_messages():
    current_user = session.get('user')
    if not current_user:
        return jsonify({'success': False, 'error': 'Unauthorized'}), 401
    data = request.get_json(silent=True) or {}
    try:
        recipient_id = int(data.get('recipient_id'))
        message_ids = list(dict.fromkeys(int(value) for value in (data.get('message_ids') or [])))[:20]
    except (TypeError, ValueError):
        return jsonify({'success': False, 'error': 'Некорректные данные пересылки'}), 400
    if not message_ids or recipient_id == int(current_user['id']):
        return jsonify({'success': False, 'error': 'Выбери сообщения и получателя'}), 400

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, username, name, avatar_url FROM users WHERE id=%s", (recipient_id,))
        recipient = cur.fetchone()
        if not recipient:
            return jsonify({'success': False, 'error': 'Получатель не найден'}), 404
        cur.execute("""
            SELECT 1 FROM blocks
            WHERE (blocker_id=%s AND blocked_id=%s) OR (blocker_id=%s AND blocked_id=%s)
        """, (current_user['id'], recipient_id, recipient_id, current_user['id']))
        if cur.fetchone():
            return jsonify({'success': False, 'error': 'Пересылка этому пользователю недоступна'}), 403

        cur.execute("SELECT id, name, username, avatar_url FROM users WHERE id=%s", (current_user['id'],))
        sender = cur.fetchone() or current_user
        forwarded_ids = []
        for message_id in message_ids:
            cur.execute("""
                SELECT m.sender_id, m.recipient_id, m.content, m.file_url, m.file_type,
                       m.voice_waveform, m.voice_duration, u.name AS original_sender_name
                FROM messages m JOIN users u ON u.id=m.sender_id
                WHERE m.id=%s
                  AND (m.sender_id=%s OR m.recipient_id=%s)
                  AND m.is_deleted=FALSE
                  AND NOT (%s = ANY(COALESCE(m.deleted_for, ARRAY[]::bigint[])))
            """, (message_id, current_user['id'], current_user['id'], current_user['id']))
            original = cur.fetchone()
            if not original:
                continue
            cur.execute("""
                INSERT INTO messages
                    (sender_id, recipient_id, content, file_url, file_type,
                     voice_waveform, voice_duration, forwarded_from)
                VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s)
                RETURNING id
            """, (
                current_user['id'], recipient_id, original['content'],
                original['file_url'] or '', original['file_type'] or 'text',
                json.dumps(original.get('voice_waveform') or []),
                original.get('voice_duration'),
                original.get('original_sender_name') or 'участника чата'
            ))
            forwarded_ids.append(cur.fetchone()['id'])
        if not forwarded_ids:
            conn.rollback()
            return jsonify({'success': False, 'error': 'Выбранные сообщения больше недоступны'}), 404
        conn.commit()
        send_android_message_push(recipient_id, forwarded_ids[-1], sender, 'Пересланное сообщение')
        return jsonify({'success': True, 'ids': forwarded_ids, 'count': len(forwarded_ids)})
    finally:
        conn.close()



@app.route('/transfer_gun', methods=['POST'])
def transfer_gun():
    current_user = session.get('user')
    if not current_user:
        return jsonify({"success": False, "error": "Unauthorized"}), 401

    data = request.get_json()
    recipient_id = data.get('recipient_id')
    amount = int(data.get('amount', 0))

    if amount <= 0 or not recipient_id:
        return jsonify({"success": False, "error": "Неверное количество GUN"}), 400

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("SELECT balance, is_admin FROM users WHERE id = %s", (current_user['id'],))
    sender_row = cur.fetchone()
    if not sender_row or sender_row['balance'] < amount:
        cur.close()
        conn.close()
        return jsonify({"success": False, "error": "Недостаточно GUN на балансе!"}), 400

    cur.execute("SELECT id, is_admin FROM users WHERE id = %s", (recipient_id,))
    recipient_row = cur.fetchone()
    if not recipient_row:
        cur.close()
        conn.close()
        return jsonify({"success": False, "error": "Получатель не найден"}), 404

    tax_amount = int(amount * 0.5)
    net_amount = amount - tax_amount

    cur.execute("UPDATE users SET balance = balance - %s WHERE id = %s", (amount, current_user['id']))

    actual_recipient_gain = amount if recipient_row['is_admin'] else net_amount
    cur.execute("UPDATE users SET balance = balance + %s WHERE id = %s", (actual_recipient_gain, recipient_id))

    if not recipient_row['is_admin'] and tax_amount > 0:
        cur.execute("SELECT id FROM users WHERE is_admin = TRUE LIMIT 1")
        admin_row = cur.fetchone()
        if admin_row:
            cur.execute("UPDATE users SET balance = balance + %s WHERE id = %s", (tax_amount, admin_row['id']))

    transfer_text = f"🎁 Подарил(а) {amount} GUN 🪙 (Комиссия системы: {tax_amount})" if not recipient_row['is_admin'] else f"🎁 Подарил(а) {amount} GUN 🪙"
    cur.execute(
        "INSERT INTO messages (sender_id, recipient_id, content) VALUES (%s, %s, %s)",
        (current_user['id'], recipient_id, transfer_text)
    )

    conn.commit()

    cur.execute("SELECT balance FROM users WHERE id = %s", (current_user['id'],))
    new_balance = cur.fetchone()['balance']

    cur.close()
    conn.close()

    session['user']['balance'] = new_balance
    return jsonify({"success": True, "new_balance": new_balance})

@app.route('/admin/delete_user', methods=['POST'])
def admin_delete_user():
    current_user = session.get('user')
    if not current_user:
        return jsonify({"success": False, "error": "Unauthorized"}), 401

    conn = get_db_connection()
    cur = conn.cursor()

    cur.execute("SELECT is_admin FROM users WHERE id = %s", (current_user['id'],))
    user_row = cur.fetchone()
    if not user_row or not user_row['is_admin']:
        cur.close()
        conn.close()
        return jsonify({"success": False, "error": "Доступ запрещен"}), 403

    data = request.get_json()
    target_user_id = data.get('user_id')

    if not target_user_id:
        cur.close()
        conn.close()
        return jsonify({"success": False, "error": "Не указан ID пользователя"}), 400

    cur.execute("DELETE FROM users WHERE id = %s", (target_user_id,))
    conn.commit()

    cur.close()
    conn.close()
    return jsonify({"success": True})

@app.route('/ping', methods=['POST'])
def ping():
    current_user = session.get('user')
    if not current_user:
        return "Unauthorized", 401

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("UPDATE users SET last_active = CURRENT_TIMESTAMP, status = 'В сети' WHERE id = %s", (current_user['id'],))
    conn.commit()
    cur.close()
    conn.close()
    return "OK", 200

@app.route('/offline', methods=['POST'])
def go_offline():
    current_user = session.get('user')
    if not current_user:
        return "Unauthorized", 401

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("UPDATE users SET status = 'Не в сети' WHERE id = %s", (current_user['id'],))
    conn.commit()
    cur.close()
    conn.close()
    return "OK", 200

@app.route('/api/search')
def api_search_users():
    """Global people discovery and search across every registered account."""
    current_user = session.get('user')
    if not current_user:
        return jsonify({"users": []}), 401

    raw_query = request.args.get('q', '').strip()[:64]
    query = raw_query[1:] if raw_query.startswith('@') else raw_query
    query = query.strip()
    pattern = f"%{query}%"

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT u.id, u.username, u.name, u.status, u.avatar_url,
                EXISTS (
                    SELECT 1 FROM messages m
                    WHERE (m.sender_id = %s AND m.recipient_id = u.id)
                       OR (m.sender_id = u.id AND m.recipient_id = %s)
                ) AS has_chat
            FROM users u
            WHERE u.id != %s
              AND NOT EXISTS (
                    SELECT 1 FROM blocks b
                    WHERE (b.blocker_id = %s AND b.blocked_id = u.id)
                       OR (b.blocker_id = u.id AND b.blocked_id = %s)
              )
              AND (
                    %s = ''
                 OR COALESCE(u.username, '') ILIKE %s
                 OR COALESCE(u.name, '') ILIKE %s
              )
            ORDER BY
                CASE WHEN %s <> '' AND lower(COALESCE(u.username, '')) = lower(%s) THEN 0 ELSE 1 END,
                CASE WHEN u.status = 'В сети' THEN 0 ELSE 1 END,
                has_chat DESC,
                lower(COALESCE(u.name, '')),
                lower(COALESCE(u.username, ''))
            LIMIT 50
        """, (
            current_user['id'], current_user['id'],
            current_user['id'],
            current_user['id'], current_user['id'],
            query, pattern, pattern, query, query
        ))
        users = cur.fetchall()
        cur.close()
        return jsonify({"users": users, "suggestions": not bool(query)})
    finally:
        conn.close()

@app.route('/search')
def search_users():
    current_user = session.get('user')
    if not current_user:
        return redirect(url_for('login'))

    query = request.args.get('q', '').strip()
    query = query[1:] if query.startswith('@') else query
    users = []

    if query:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT id, username, name, status, bio, is_admin, avatar_url FROM users 
            WHERE (username ILIKE %s OR name ILIKE %s) AND id != %s
        """, (f"%{query}%", f"%{query}%", current_user['id']))
        users = cur.fetchall()
        cur.close()
        conn.close()

    return render_template('search.html', current_user=current_user, users=users, query=query)

@app.route('/shop')
def shop():
    current_user = session.get('user')
    if not current_user:
        return redirect(url_for('login'))
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT balance FROM users WHERE id = %s", (current_user['id'],))
    row = cur.fetchone()
    if row:
        current_user['balance'] = row['balance']
    cur.execute("""
        SELECT DISTINCT u.id, u.username, u.name
        FROM users u
        JOIN messages m ON (u.id = m.sender_id OR u.id = m.recipient_id)
        WHERE (m.sender_id = %s OR m.recipient_id = %s) AND u.id != %s
          AND u.id NOT IN (SELECT blocked_id FROM blocks WHERE blocker_id = %s)
          AND %s NOT IN (SELECT blocked_id FROM blocks WHERE blocker_id = u.id)
        ORDER BY u.username
    """, (current_user['id'], current_user['id'], current_user['id'], current_user['id'], current_user['id']))
    chat_users = cur.fetchall()
    cur.close()
    conn.close()
    return render_template('shop.html', current_user=current_user, chat_users=chat_users)



GIFT_BACKGROUNDS = {
    "aurora": {"name": "Aurora Glass", "surcharge": 0, "css": "radial-gradient(circle at 22% 16%,#f4ffff 0%,#a6e8ed 42%,#5666b8 100%)"},
    "neon": {"name": "Neon Pulse", "surcharge": 200, "css": "radial-gradient(circle at 22% 16%,#fff0ff 0%,#ed75d5 42%,#6b3bba 100%)"},
    "ocean": {"name": "Deep Ocean", "surcharge": 400, "css": "radial-gradient(circle at 22% 16%,#e0fbff 0%,#4bbbd5 42%,#174879 100%)"},
    "obsidian": {"name": "Obsidian", "surcharge": 700, "css": "radial-gradient(circle at 22% 16%,#e4e4f2 0%,#55566d 42%,#171827 100%)"},
    "prism": {"name": "Prism Holo", "surcharge": 1000, "css": "radial-gradient(circle at 22% 16%,#fff3cf 0%,#bda2ff 42%,#4d68ba 100%)"},
}

def redk_price(issue_number, minted_at, background_key="aurora"):
    issue_number = int(issue_number or 1)
    background = GIFT_BACKGROUNDS.get(background_key, GIFT_BACKGROUNDS["aurora"])
    if issue_number == 1:
        minted_at = minted_at or datetime.now(timezone.utc)
        if minted_at.tzinfo is None:
            minted_at = minted_at.replace(tzinfo=timezone.utc)
        age_days = max(0, (datetime.now(timezone.utc) - minted_at).days)
        base_price = 20000 + age_days * 250
    else:
        base_price = max(500, 20000 - (((issue_number - 1) // 10) * 150))
    return base_price + background["surcharge"]


@app.route('/api/gifts')
def api_gifts():
    current_user = session.get('user')
    if not current_user:
        return jsonify({"success": False, "error": "Войди в аккаунт"}), 401

    page = max(1, request.args.get('page', 1, type=int))
    page_size = 60
    offset = (page - 1) * page_size
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT gi.id::text AS id, gi.series_slug, gi.issue_number, gi.minted_at,
                   gs.title, gs.rarity, gs.price AS base_price, gs.accent, gs.background, gs.emoji,
                   COUNT(*) OVER()::integer AS available_count
            FROM gift_instances gi
            JOIN gift_series gs ON gs.slug = gi.series_slug
            WHERE gs.enabled = TRUE AND gs.rarity = 'REDK'
              AND gi.owner_id IS NULL AND gi.listed_price IS NULL
            ORDER BY gi.issue_number ASC, gi.series_slug ASC
            LIMIT %s OFFSET %s
        """, (page_size + 1, offset))
        rare_rows = cur.fetchall()
        has_more = len(rare_rows) > page_size
        rare_rows = rare_rows[:page_size]

        available = []
        for row in rare_rows:
            item = dict(row)
            item["price_by_background"] = {
                key: redk_price(item["issue_number"], item["minted_at"], key)
                for key in GIFT_BACKGROUNDS
            }
            item["price"] = item["price_by_background"]["aurora"]
            item["background_key"] = "aurora"
            available.append(item)

        if page == 1:
            cur.execute("""
                SELECT gs.slug AS series_slug, gs.title, gs.rarity, gs.price AS base_price,
                       gs.accent, gs.background, gs.emoji, NULL::integer AS issue_number,
                       0::integer AS available_count, NULL::text AS id, TRUE AS sold_out
                FROM gift_series gs
                WHERE gs.enabled = TRUE AND gs.rarity = 'REDK'
                  AND NOT EXISTS (
                    SELECT 1 FROM gift_instances gi
                    WHERE gi.series_slug = gs.slug AND gi.owner_id IS NULL AND gi.listed_price IS NULL
                  )
                ORDER BY gs.slug
            """)
            for row in cur.fetchall():
                item = dict(row)
                item["price_by_background"] = {
                    key: redk_price(1, None, key) for key in GIFT_BACKGROUNDS
                }
                item["price"] = item["price_by_background"]["aurora"]
                item["sold_out"] = True
                available.append(item)

        cur.execute("""
            SELECT gs.slug AS series_slug, gs.title, gs.rarity, gs.price,
                   gs.accent, gs.background, gs.emoji,
                   gs.minted_count + 1 AS issue_number, 1::integer AS available_count,
                   NULL::text AS id
            FROM gift_series gs
            WHERE gs.enabled = TRUE AND gs.rarity = 'Обычный'
            ORDER BY gs.price ASC, gs.slug ASC
        """)
        ordinary_rows = [dict(row) for row in cur.fetchall()]
        available.extend(ordinary_rows)

        cur.execute("""
            SELECT gi.id::text AS id, gi.series_slug, gi.issue_number, gi.minted_at,
                   gi.background_key, gi.purchase_price, gi.listed_price, gi.listed_at,
                   gs.title, gs.rarity, gs.price, gs.accent, gs.background, gs.emoji
            FROM gift_instances gi
            JOIN gift_series gs ON gs.slug = gi.series_slug
            WHERE gi.owner_id = %s
            ORDER BY gi.acquired_at DESC NULLS LAST, gi.minted_at DESC
            LIMIT 100
        """, (current_user['id'],))
        owned = [dict(row) for row in cur.fetchall()]

        return jsonify({
            "success": True,
            "available": available,
            "owned": owned,
            "backgrounds": GIFT_BACKGROUNDS,
            "has_more": has_more,
            "next_page": page + 1
        }), 200, {"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"}
    except Exception as error:
        conn.rollback()
        app.logger.exception("Gift catalog query failed")
        return jsonify({"success": False, "error": "Ошибка базы каталога: " + str(error)}), 500
    finally:
        cur.close()
        conn.close()


@app.route('/api/gifts/market')
def api_gift_market():
    current_user = session.get('user')
    if not current_user:
        return jsonify({"success": False, "error": "Войди в аккаунт"}), 401
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT gi.id::text AS id, gi.series_slug, gi.issue_number, gi.minted_at,
                   gi.background_key, gi.purchase_price, gi.listed_price, gi.listed_at,
                   gs.title, gs.rarity, gs.accent, gs.background, gs.emoji,
                   u.username AS owner_username, u.id AS owner_id
            FROM gift_instances gi
            JOIN gift_series gs ON gs.slug = gi.series_slug
            JOIN users u ON u.id = gi.owner_id
            WHERE gi.owner_id IS NOT NULL AND gi.listed_price IS NOT NULL
            ORDER BY gi.listed_at DESC NULLS LAST
            LIMIT 60
        """)
        listings = [dict(row) for row in cur.fetchall()]
        return jsonify({"success": True, "listings": listings}), 200, {"Cache-Control": "no-store"}
    except Exception:
        conn.rollback()
        app.logger.exception("Gift marketplace query failed")
        return jsonify({"success": False, "error": "Не удалось загрузить торговую площадку"}), 500
    finally:
        cur.close()
        conn.close()


@app.route('/api/gifts/buy', methods=['POST'])
def buy_rare_gift():
    current_user = session.get('user')
    if not current_user:
        return jsonify({"success": False, "error": "Войди в аккаунт"}), 401
    data = request.get_json(silent=True) or {}
    instance_id = data.get('instance_id')
    series_slug = data.get('series_slug')
    background_key = data.get('background_key', 'aurora')
    if background_key not in GIFT_BACKGROUNDS:
        return jsonify({"success": False, "error": "Неизвестный фон"}), 400

    conn = get_db_connection()
    cur = conn.cursor()
    try:
        if series_slug:
            cur.execute("""
                SELECT slug, title, rarity, price, minted_count
                FROM gift_series WHERE slug = %s AND enabled = true
                FOR UPDATE
            """, (series_slug,))
            series = cur.fetchone()
            if not series or series['rarity'] != 'Обычный':
                conn.rollback()
                return jsonify({"success": False, "error": "Обычный подарок не найден"}), 404
            issue_number = int(series['minted_count']) + 1
            price = int(series['price'])
            cur.execute("""
                UPDATE gift_series SET minted_count = minted_count + 1
                WHERE slug = %s
            """, (series_slug,))
            cur.execute("""
                INSERT INTO gift_instances
                  (series_slug, serial_number, issue_number, owner_id, acquired_at, background_key, purchase_price)
                VALUES (%s, %s, %s, %s, now(), 'aurora', %s)
                RETURNING id
            """, (series_slug, issue_number, issue_number, current_user['id'], price))
            created = cur.fetchone()
            gift = {"id": created['id'], "title": series['title'], "issue_number": issue_number}
        else:
            if not instance_id:
                conn.rollback()
                return jsonify({"success": False, "error": "Подарок не выбран"}), 400
            cur.execute("""
                SELECT gi.id, gi.series_slug, gi.issue_number, gi.minted_at,
                       gs.price, gs.title, gs.rarity
                FROM gift_instances gi
                JOIN gift_series gs ON gs.slug = gi.series_slug
                WHERE gi.id = %s AND gi.owner_id IS NULL AND gi.listed_price IS NULL
                  AND gs.enabled = TRUE AND gs.rarity = 'REDK'
                FOR UPDATE OF gi
            """, (instance_id,))
            gift = cur.fetchone()
            if not gift:
                conn.rollback()
                return jsonify({"success": False, "error": "Этот экземпляр уже забрали"}), 409
            price = redk_price(gift['issue_number'], gift['minted_at'], background_key)
            cur.execute("""
                UPDATE gift_instances
                SET owner_id = %s, acquired_at = now(), background_key = %s, purchase_price = %s
                WHERE id = %s AND owner_id IS NULL AND listed_price IS NULL
            """, (current_user['id'], background_key, price, instance_id))
            if cur.rowcount != 1:
                conn.rollback()
                return jsonify({"success": False, "error": "Экземпляр уже купили"}), 409

        cur.execute("""
            UPDATE users SET balance = balance - %s
            WHERE id = %s AND balance >= %s
            RETURNING balance
        """, (price, current_user['id'], price))
        user_row = cur.fetchone()
        if not user_row:
            conn.rollback()
            return jsonify({"success": False, "error": "Не хватает GUN"}), 400
        conn.commit()
        session['user']['balance'] = user_row['balance']
        return jsonify({
            "success": True, "new_balance": user_row['balance'],
            "title": gift['title'], "issue_number": gift['issue_number'], "price": price
        })
    except Exception:
        conn.rollback()
        app.logger.exception("Gift purchase failed")
        raise
    finally:
        cur.close()
        conn.close()


@app.route('/api/gifts/send', methods=['POST'])
def send_rare_gift():
    current_user = session.get('user')
    if not current_user:
        return jsonify({"success": False, "error": "Войди в аккаунт"}), 401
    data = request.get_json(silent=True) or {}
    instance_id = data.get('instance_id')
    username = (data.get('username') or '').strip().lstrip('@')
    if not instance_id or not username:
        return jsonify({"success": False, "error": "Выбери подарок и укажи username"}), 400

    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT id FROM users WHERE lower(username) = lower(%s)", (username,))
        recipient = cur.fetchone()
        if not recipient:
            conn.rollback()
            return jsonify({"success": False, "error": "Пользователь не найден"}), 404
        recipient_id = recipient['id']
        cur.execute("""
            SELECT 1 FROM blocks
            WHERE (blocker_id = %s AND blocked_id = %s)
               OR (blocker_id = %s AND blocked_id = %s)
        """, (current_user['id'], recipient_id, recipient_id, current_user['id']))
        if cur.fetchone():
            conn.rollback()
            return jsonify({"success": False, "error": "Нельзя отправить подарок этому пользователю"}), 403
        cur.execute("""
            SELECT gi.id, gi.issue_number, gi.background_key,
                   gs.title, gs.rarity, gs.accent, gs.background, gs.emoji
            FROM gift_instances gi
            JOIN gift_series gs ON gs.slug = gi.series_slug
            WHERE gi.id = %s AND gi.owner_id = %s AND gi.listed_price IS NULL
            FOR UPDATE OF gi
        """, (instance_id, current_user['id']))
        gift = cur.fetchone()
        if not gift:
            conn.rollback()
            return jsonify({"success": False, "error": "Подарок не найден в твоей коллекции или выставлен на продажу"}), 404

        cur.execute("""
            UPDATE gift_instances
            SET owner_id = %s, acquired_at = now()
            WHERE id = %s AND owner_id = %s AND listed_price IS NULL
        """, (recipient_id, instance_id, current_user['id']))
        background_css = GIFT_BACKGROUNDS.get(gift['background_key'] or 'aurora', GIFT_BACKGROUNDS['aurora'])['css']
        cur.execute("""
            INSERT INTO messages
              (sender_id, recipient_id, content, file_url, file_type,
               gift_instance_id, gift_title, gift_rarity, gift_accent, gift_issue_number, gift_background, gift_emoji)
            VALUES (%s, %s, %s, '', 'gift', %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
        """, (current_user['id'], recipient_id, 'Подарок: ' + gift['title'],
              instance_id, gift['title'], gift['rarity'], gift['accent'],
              gift['issue_number'], background_css, gift['emoji']))
        message = cur.fetchone()
        conn.commit()
        return jsonify({"success": True, "message_id": message['id'], "recipient": username})
    except Exception:
        conn.rollback()
        app.logger.exception("Gift transfer failed")
        raise
    finally:
        cur.close()
        conn.close()


@app.route('/api/gifts/list', methods=['POST'])
def list_gift_for_sale():
    current_user = session.get('user')
    if not current_user:
        return jsonify({"success": False, "error": "Войди в аккаунт"}), 401
    data = request.get_json(silent=True) or {}
    instance_id = data.get('instance_id')
    try:
        price = int(data.get('price', 0))
    except (TypeError, ValueError):
        price = 0
    if not instance_id or not 500 <= price <= 100000:
        return jsonify({"success": False, "error": "Цена перепродажи должна быть от 500 до 100 000 GUN"}), 400
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            UPDATE gift_instances SET listed_price = %s, listed_at = now()
            WHERE id = %s AND owner_id = %s AND listed_price IS NULL
            RETURNING id
        """, (price, instance_id, current_user['id']))
        if not cur.fetchone():
            conn.rollback()
            return jsonify({"success": False, "error": "Этот подарок нельзя выставить на продажу"}), 409
        conn.commit()
        return jsonify({"success": True})
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


@app.route('/api/gifts/unlist', methods=['POST'])
def unlist_gift():
    current_user = session.get('user')
    if not current_user:
        return jsonify({"success": False, "error": "Войди в аккаунт"}), 401
    data = request.get_json(silent=True) or {}
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            UPDATE gift_instances SET listed_price = NULL, listed_at = NULL
            WHERE id = %s AND owner_id = %s AND listed_price IS NOT NULL
            RETURNING id
        """, (data.get('instance_id'), current_user['id']))
        if not cur.fetchone():
            conn.rollback()
            return jsonify({"success": False, "error": "Лот не найден"}), 404
        conn.commit()
        return jsonify({"success": True})
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


@app.route('/api/gifts/market/buy', methods=['POST'])
def buy_market_gift():
    current_user = session.get('user')
    if not current_user:
        return jsonify({"success": False, "error": "Войди в аккаунт"}), 401
    data = request.get_json(silent=True) or {}
    instance_id = data.get('instance_id')
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT gi.id, gi.owner_id, gi.issue_number, gi.background_key, gi.listed_price,
                   gs.title, gs.rarity, gs.accent, gs.emoji
            FROM gift_instances gi
            JOIN gift_series gs ON gs.slug = gi.series_slug
            WHERE gi.id = %s AND gi.owner_id IS NOT NULL AND gi.listed_price IS NOT NULL
            FOR UPDATE OF gi
        """, (instance_id,))
        gift = cur.fetchone()
        if not gift or gift['owner_id'] == current_user['id']:
            conn.rollback()
            return jsonify({"success": False, "error": "Этот лот недоступен"}), 404
        seller_id = gift['owner_id']
        price = int(gift['listed_price'])
        cur.execute("""
            UPDATE users SET balance = balance - %s
            WHERE id = %s AND balance >= %s RETURNING balance
        """, (price, current_user['id'], price))
        buyer = cur.fetchone()
        if not buyer:
            conn.rollback()
            return jsonify({"success": False, "error": "Не хватает GUN"}), 400
        cur.execute("UPDATE users SET balance = balance + %s WHERE id = %s", (price, seller_id))
        cur.execute("""
            UPDATE gift_instances
            SET owner_id = %s, acquired_at = now(), listed_price = NULL, listed_at = NULL
            WHERE id = %s AND owner_id = %s AND listed_price = %s
        """, (current_user['id'], instance_id, seller_id, price))
        if cur.rowcount != 1:
            conn.rollback()
            return jsonify({"success": False, "error": "Лот уже купили"}), 409
        background_css = GIFT_BACKGROUNDS.get(gift['background_key'] or 'aurora', GIFT_BACKGROUNDS['aurora'])['css']
        cur.execute("""
            INSERT INTO messages
              (sender_id, recipient_id, content, file_url, file_type,
               gift_instance_id, gift_title, gift_rarity, gift_accent, gift_issue_number, gift_background, gift_emoji)
            VALUES (%s, %s, %s, '', 'gift', %s, %s, %s, %s, %s, %s, %s)
        """, (seller_id, current_user['id'], 'Вы приобрели: ' + gift['title'],
              instance_id, gift['title'], gift['rarity'], gift['accent'],
              gift['issue_number'], background_css, gift['emoji']))
        conn.commit()
        session['user']['balance'] = buyer['balance']
        return jsonify({"success": True, "new_balance": buyer['balance'], "price": price})
    except Exception:
        conn.rollback()
        app.logger.exception("Marketplace purchase failed")
        raise
    finally:
        cur.close()
        conn.close()


@app.route('/profile/<int:user_id>', methods=['GET', 'POST'])
@app.route('/profile/<int:user_id>', methods=['GET', 'POST'])
def view_profile(user_id):
    current_user = session.get('user')
    if not current_user:
        return redirect(url_for('login'))

    conn = get_db_connection()
    cur = conn.cursor()
    if request.method == 'POST':
        if user_id != current_user['id']:
            cur.close()
            conn.close()
            return "Forbidden", 403
        new_name = (request.form.get('name') or '').strip()[:60]
        new_username = (request.form.get('username') or '').strip()
        if new_username.startswith('@'):
            new_username = new_username[1:]
        new_bio = (request.form.get('bio') or '').strip()[:500]
        if not new_name:
            cur.close()
            conn.close()
            return "Имя не может быть пустым", 400
        if not re.fullmatch(r'[A-Za-z0-9_]{3,30}', new_username):
            cur.close()
            conn.close()
            return "Username: 3–30 символов, только латинские буквы, цифры и _", 400
        cur.execute("SELECT id FROM users WHERE lower(username) = lower(%s) AND id != %s", (new_username, current_user['id']))
        if cur.fetchone():
            cur.close()
            conn.close()
            return "Этот username уже занят", 409
        avatar_file = request.files.get('avatar')
        avatar_url = current_user.get('avatar_url', '')
        if avatar_file and avatar_file.filename:
            filename = secure_filename(avatar_file.filename)
            file_ext = filename.rsplit('.', 1)[1].lower() if '.' in filename else ''
            if file_ext not in {'png', 'jpg', 'jpeg', 'webp', 'gif'} or not (avatar_file.content_type or '').startswith('image/'):
                cur.close()
                conn.close()
                return "Поддерживаются только изображения", 400
            if not supabase:
                cur.close()
                conn.close()
                return "Хранилище изображений не настроено", 503
            unique_filename = f"profile_{current_user['id']}_{uuid.uuid4()}.{file_ext}"
            try:
                supabase.storage.from_('uploads').upload(
                    path=unique_filename,
                    file=avatar_file.read(),
                    file_options={"content-type": avatar_file.content_type}
                )
                avatar_url = supabase.storage.from_('uploads').get_public_url(unique_filename)
            except Exception:
                cur.close()
                conn.close()
                return "Не удалось загрузить аватар", 502
        cur.execute("""
            UPDATE users SET name = %s, username = %s, bio = %s, avatar_url = %s
            WHERE id = %s
        """, (new_name, new_username, new_bio, avatar_url, current_user['id']))
        conn.commit()
        session['user']['name'] = new_name
        session['user']['username'] = new_username
        session['user']['bio'] = new_bio
        session['user']['avatar_url'] = avatar_url

    cur.execute("SELECT id, username, name, status, bio, is_admin, avatar_url FROM users WHERE id = %s", (user_id,))
    profile_user = cur.fetchone()

    cur.execute("SELECT * FROM blocks WHERE blocker_id = %s AND blocked_id = %s", (current_user['id'], user_id))
    is_blocked = cur.fetchone() is not None

    cur.execute("""
        SELECT gi.id::text AS id, gi.issue_number, gi.background_key, gi.listed_price,
               gs.slug AS series_slug, gs.title, gs.rarity, gs.accent, gs.emoji, gs.background
        FROM gift_instances gi JOIN gift_series gs ON gs.slug = gi.series_slug
        WHERE gi.owner_id = %s ORDER BY gi.acquired_at DESC NULLS LAST LIMIT 24
    """, (user_id,))
    profile_gifts = cur.fetchall()
    for gift in profile_gifts:
        selected_bg = GIFT_BACKGROUNDS.get(gift.get('background_key') or 'aurora')
        gift['background_css'] = selected_bg['css'] if selected_bg and gift.get('rarity') == 'REDK' else gift.get('background')

    cur.close()
    conn.close()

    if not profile_user:
        return "Пользователь не найден", 404

    return render_template('profile.html', current_user=current_user, profile_user=profile_user, is_blocked=is_blocked, profile_gifts=profile_gifts)

@app.route('/settings', methods=['GET', 'POST'])
def settings():
    current_user = session.get('user')
    if not current_user:
        return redirect(url_for('login'))

    conn = get_db_connection()
    cur = conn.cursor()

    # Profile editing lives on the profile page; settings only controls appearance.

    cur.execute("SELECT name, username, bio, balance, is_admin, avatar_url FROM users WHERE id = %s", (current_user['id'],))
    user_data = cur.fetchone()
    cur.close()
    conn.close()

    return render_template('settings.html', current_user=current_user, user_data=user_data)

@app.route('/block/<int:user_id>', methods=['POST'])
def toggle_block(user_id):
    current_user = session.get('user')
    if not current_user:
        return "Unauthorized", 401

    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("SELECT * FROM blocks WHERE blocker_id = %s AND blocked_id = %s", (current_user['id'], user_id))
    if cur.fetchone():
        cur.execute("DELETE FROM blocks WHERE blocker_id = %s AND blocked_id = %s", (current_user['id'], user_id))
    else:
        cur.execute("INSERT INTO blocks (blocker_id, blocked_id) VALUES (%s, %s)", (current_user['id'], user_id))
    
    conn.commit()
    cur.close()
    conn.close()

    return redirect(url_for('view_profile', user_id=user_id))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if session.get('user'):
        return redirect(url_for('index'))
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        if username.startswith('@'):
            username = username[1:]
        password = request.form.get('password') or ''
        if not re.fullmatch(r'[A-Za-z0-9_]{3,30}', username):
            return render_template('login.html', error="Проверь имя пользователя."), 400
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE lower(username) = lower(%s)", (username,))
        user = cur.fetchone()
        if user and check_password_hash(user['password_hash'], password):
            cur.execute("UPDATE users SET status = 'В сети', last_active = CURRENT_TIMESTAMP WHERE id = %s", (user['id'],))
            conn.commit()
            session['user'] = {
                'id': user['id'], 'name': user['name'], 'username': user['username'],
                'balance': user.get('balance', 0), 'is_admin': user.get('is_admin', False),
                'avatar_url': user.get('avatar_url', '')
            }
            session['show_welcome'] = True
            cur.close()
            conn.close()
            return redirect(url_for('index'))
        cur.close()
        conn.close()
        return render_template('login.html', error="Неверное имя пользователя или пароль."), 401
    return render_template('login.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if session.get('user'):
        return redirect(url_for('index'))
    if request.method == 'POST':
        if 'terms_agree' not in request.form:
            return render_template('register.html', error="Нужно принять политику конфиденциальности и условия использования."), 400
        name = (request.form.get('name') or '').strip()
        username = (request.form.get('username') or '').strip()
        if username.startswith('@'):
            username = username[1:]
        password = request.form.get('password') or ''
        if not name:
            return render_template('register.html', error="Укажи своё имя."), 400
        if not re.fullmatch(r'[A-Za-z0-9_]{3,30}', username):
            return render_template('register.html', error="Имя пользователя должно содержать 3–30 латинских букв, цифр или подчёркиваний."), 400
        password_error = None
        if len(password) < 12:
            password_error = "Пароль должен содержать минимум 12 символов."
        elif not password.isascii():
            password_error = "Используй только латинские буквы, цифры и специальные символы. Русские буквы запрещены."
        elif not re.search(r"[a-z]", password):
            password_error = "Добавь хотя бы одну строчную латинскую букву (a–z)."
        elif not re.search(r"[A-Z]", password):
            password_error = "Добавь хотя бы одну заглавную латинскую букву (A–Z)."
        elif not re.search(r"[0-9]", password):
            password_error = "Добавь хотя бы одну цифру (0–9)."
        elif not re.search(r"[^A-Za-z0-9\s]", password):
            password_error = "Добавь хотя бы один специальный символ, например !, @, # или _."
        if password_error:
            return render_template('register.html', error=password_error), 400

        password_hash = generate_password_hash(password)
        conn = None
        cur = None
        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("SELECT id FROM users WHERE lower(username) = lower(%s) LIMIT 1", (username,))
            if cur.fetchone():
                conn.rollback()
                return render_template('register.html', error="Это имя пользователя уже занято. Придумай другое."), 409
            cur.execute(
                """INSERT INTO users
                   (name, username, password_hash, status, balance, bio, last_active, is_admin, avatar_url)
                   VALUES (%s, %s, %s, 'В сети', 0, '', CURRENT_TIMESTAMP, FALSE, '')
                   RETURNING id, name, username, balance, is_admin, avatar_url""",
                (name, username, password_hash)
            )
            created_user = cur.fetchone()
            conn.commit()
            session['user'] = {
                'id': created_user['id'], 'name': created_user['name'], 'username': created_user['username'],
                'balance': created_user.get('balance', 0), 'is_admin': created_user.get('is_admin', False),
                'avatar_url': created_user.get('avatar_url', '')
            }
            session['show_welcome'] = True
            return redirect(url_for('index'))
        except Exception as exc:
            if conn:
                conn.rollback()
            if getattr(exc, 'pgcode', None) == '23505':
                return render_template('register.html', error="Это имя пользователя уже занято. Придумай другое."), 409
            app.logger.exception("Account registration failed")
            if isinstance(exc, psycopg2.OperationalError):
                return render_template('register.html', error="Регистрация временно недоступна: база данных не отвечает. Попробуй позже."), 503
            return render_template('register.html', error="Не удалось создать аккаунт из-за ошибки сервера. Попробуй ещё раз."), 500
        finally:
            if cur:
                cur.close()
            if conn:
                conn.close()
    return render_template('register.html')



_firebase_app_instance = None

def get_firebase_admin_app():
    """Return Firebase Admin app when credentials are configured; otherwise disable push safely."""
    global _firebase_app_instance
    if _firebase_app_instance is not None:
        return _firebase_app_instance
    raw_credentials = os.environ.get('FIREBASE_SERVICE_ACCOUNT_JSON')
    if not raw_credentials:
        return None
    try:
        import firebase_admin
        from firebase_admin import credentials
        try:
            _firebase_app_instance = firebase_admin.get_app()
        except ValueError:
            service_account = json.loads(raw_credentials)
            options = {}
            project_id = os.environ.get('FIREBASE_PROJECT_ID') or service_account.get('project_id')
            if project_id:
                options['projectId'] = project_id
            _firebase_app_instance = firebase_admin.initialize_app(
                credentials.Certificate(service_account), options=options
            )
        return _firebase_app_instance
    except Exception:
        app.logger.exception("Firebase Admin initialization failed")
        return None


def send_android_call_push(recipient_id, call_id, mode, caller):
    """Send a high-priority FCM data message so Android can show its native call UI."""
    firebase_app = get_firebase_admin_app()
    if firebase_app is None:
        app.logger.warning("Incoming-call push skipped: Firebase credentials are not configured")
        return
    try:
        from firebase_admin import messaging
        conn = get_db_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT token FROM app_private.device_push_tokens WHERE user_id=%s",
                (recipient_id,)
            )
            tokens = [row['token'] for row in cur.fetchall()]
        finally:
            conn.close()
        for token in tokens:
            message = messaging.Message(
                token=token,
                data={
                    'type': 'incoming_call',
                    'call_id': str(call_id),
                    'mode': str(mode),
                    'caller_name': str(caller.get('name') or caller.get('username') or 'Новый звонок'),
                    'caller_username': str(caller.get('username') or ''),
                    'caller_avatar_url': str(caller.get('avatar_url') or ''),
                    'caller_id': str(caller.get('id') or ''),
                },
                android=messaging.AndroidConfig(
                    priority='high',
                    ttl=timedelta(seconds=90)
                )
            )
            try:
                messaging.send(message, app=firebase_app)
            except messaging.UnregisteredError:
                cleanup = get_db_connection()
                try:
                    cleanup.cursor().execute(
                        "DELETE FROM app_private.device_push_tokens WHERE token=%s", (token,)
                    )
                    cleanup.commit()
                finally:
                    cleanup.close()
    except Exception:
        app.logger.exception("Unable to deliver Android incoming-call push")


def send_android_message_push(recipient_id, message_id, sender, body):
    """Send an Android FCM data notification for a newly stored chat message."""
    firebase_app = get_firebase_admin_app()
    if firebase_app is None:
        app.logger.info("Message push skipped: Firebase credentials are not configured")
        return
    try:
        from firebase_admin import messaging
        conn = get_db_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT token FROM app_private.device_push_tokens WHERE user_id=%s", (recipient_id,))
            tokens = [row['token'] for row in cur.fetchall()]
        finally:
            conn.close()
        for token in tokens:
            message = messaging.Message(
                token=token,
                data={
                    'type': 'incoming_message',
                    'message_id': str(message_id),
                    'sender_id': str(sender.get('id') or ''),
                    'sender_name': str(sender.get('name') or sender.get('username') or 'Новое сообщение')[:100],
                    'sender_avatar_url': str(sender.get('avatar_url') or ''),
                    'body': str(body or 'Вам пришло новое сообщение')[:500],
                },
                android=messaging.AndroidConfig(
                    priority='high',
                    ttl=timedelta(hours=24)
                )
            )
            try:
                messaging.send(message, app=firebase_app)
            except messaging.UnregisteredError:
                cleanup = get_db_connection()
                try:
                    cur = cleanup.cursor()
                    cur.execute("DELETE FROM app_private.device_push_tokens WHERE token=%s", (token,))
                    cleanup.commit()
                finally:
                    cleanup.close()
    except Exception:
        app.logger.exception("Unable to deliver Android message push")


@app.route('/api/push/register', methods=['POST', 'DELETE'])
def api_push_register():
    current_user = session.get('user')
    if not current_user:
        return jsonify({'error': 'Unauthorized'}), 401
    data = request.get_json(silent=True) or {}
    token = str(data.get('token') or '').strip()
    if request.method == 'POST' and (not token or len(token) > 4096):
        return jsonify({'error': 'Invalid device token'}), 400
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        if request.method == 'DELETE':
            if token:
                cur.execute(
                    "DELETE FROM app_private.device_push_tokens WHERE user_id=%s AND token=%s",
                    (current_user['id'], token)
                )
        else:
            cur.execute("""
                INSERT INTO app_private.device_push_tokens(user_id, token, platform, updated_at)
                VALUES (%s, %s, 'android', NOW())
                ON CONFLICT (token) DO UPDATE
                SET user_id=EXCLUDED.user_id, platform='android', updated_at=NOW()
            """, (current_user['id'], token))
        conn.commit()
        return jsonify({'success': True})
    finally:
        conn.close()


def ensure_call_schema(cur):
    # Call tables are provisioned by the Supabase migration.
    return None


@app.route('/api/calls/start', methods=['POST'])
def api_call_start():
    current_user = session.get('user')
    if not current_user:
        return jsonify({'error':'Unauthorized'}), 401
    data = request.get_json(silent=True) or {}
    try:
        recipient_id = int(data.get('recipient_id'))
    except (TypeError, ValueError):
        return jsonify({'error':'Invalid recipient'}), 400
    mode = data.get('mode')
    if mode not in ('audio','video') or recipient_id == int(current_user['id']):
        return jsonify({'error':'Invalid call'}), 400
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        ensure_call_schema(cur)
        cur.execute("""
            SELECT id, name, username, avatar_url,
                   (last_active > NOW() - INTERVAL '15 seconds') AS is_online,
                   last_active::text AS last_active
            FROM users WHERE id=%s
        """, (recipient_id,))
        recipient = cur.fetchone()
        if not recipient:
            conn.rollback()
            return jsonify({'error':'Пользователь не найден'}), 404
        cur.execute("""
            SELECT 1 FROM blocks WHERE
            (blocker_id=%s AND blocked_id=%s) OR (blocker_id=%s AND blocked_id=%s)
        """, (current_user['id'],recipient_id,recipient_id,current_user['id']))
        if cur.fetchone():
            conn.rollback()
            return jsonify({'error':'Звонок недоступен'}), 403
        cur.execute("""
            UPDATE app_private.call_sessions SET status='ended', updated_at=NOW()
            WHERE status IN ('ringing','active')
              AND (caller_id=%s OR recipient_id=%s OR caller_id=%s OR recipient_id=%s)
        """, (current_user['id'],current_user['id'],recipient_id,recipient_id))
        call_id = str(uuid.uuid4())
        cur.execute("""
            INSERT INTO app_private.call_sessions(id,caller_id,recipient_id,mode)
            VALUES (%s,%s,%s,%s)
        """, (call_id,current_user['id'],recipient_id,mode))
        conn.commit()
        send_android_call_push(recipient_id, call_id, mode, current_user)
        return jsonify({'success':True,'call_id':call_id,'mode':mode,'recipient':{'name':recipient.get('name') or 'Пользователь','avatar_url':recipient.get('avatar_url') or '', 'is_online':bool(recipient.get('is_online')), 'last_active':recipient.get('last_active')}})
    finally:
        conn.close()


@app.route('/api/calls/incoming', methods=['GET'])
def api_call_incoming():
    current_user = session.get('user')
    if not current_user:
        return jsonify({'call':None}), 401
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        ensure_call_schema(cur)
        cur.execute("""
            SELECT c.id::text AS id,c.mode,c.caller_id,u.username,u.name,u.avatar_url,
                   (u.last_active > NOW() - INTERVAL '15 seconds') AS is_online,
                   u.last_active::text AS last_active
            FROM app_private.call_sessions c JOIN users u ON u.id=c.caller_id
            WHERE c.recipient_id=%s AND c.status='ringing'
              AND c.created_at > NOW() - INTERVAL '90 seconds'
            ORDER BY c.created_at DESC LIMIT 1
        """, (current_user['id'],))
        row=cur.fetchone()
        conn.commit()
        return jsonify({'call':dict(row) if row else None})
    finally:
        conn.close()


@app.route('/api/calls/<call_id>/signal', methods=['GET','POST'])
def api_call_signal(call_id):
    current_user = session.get('user')
    if not current_user:
        return jsonify({'error':'Unauthorized'}), 401
    conn = get_db_connection()
    try:
        cur=conn.cursor()
        ensure_call_schema(cur)
        cur.execute("""
            SELECT caller_id,recipient_id,status FROM app_private.call_sessions WHERE id=%s
        """, (call_id,))
        call=cur.fetchone()
        if not call or int(current_user['id']) not in (int(call['caller_id']),int(call['recipient_id'])):
            conn.rollback()
            return jsonify({'error':'Call not found'}),404
        if request.method == 'POST':
            data=request.get_json(silent=True) or {}
            kind=data.get('type')
            allowed={'offer','answer','candidate','accept','reject','end'}
            if kind not in allowed:
                return jsonify({'error':'Invalid signal'}),400
            payload=data.get('payload') or {}
            if kind in ('reject','end'):
                if call.get('status') == 'ringing':
                    caller_id, recipient_id = int(call['caller_id']), int(call['recipient_id'])
                    cur.execute("UPDATE app_private.call_sessions SET status=%s,updated_at=NOW() WHERE id=%s AND status='ringing'",
                                ('rejected' if kind=='reject' else 'ended',call_id))
                    if cur.rowcount:
                        cur.execute("SELECT mode FROM app_private.call_sessions WHERE id=%s",(call_id,))
                        call_mode_row=cur.fetchone() or {}
                        call_label='Видеозвонок' if call_mode_row.get('mode')=='video' else 'Аудиозвонок'
                        cur.execute("""
                            INSERT INTO messages(sender_id,recipient_id,content,file_url,file_type)
                            VALUES (%s,%s,'call_cancelled · ' || %s,'','call')
                        """,(caller_id,recipient_id,call_label))
                else:
                    cur.execute("UPDATE app_private.call_sessions SET status=%s,updated_at=NOW() WHERE id=%s",
                                ('rejected' if kind=='reject' else 'ended',call_id))
            elif kind=='accept':
                cur.execute("UPDATE app_private.call_sessions SET status='active',updated_at=NOW() WHERE id=%s AND status='ringing'",(call_id,))
                if not cur.rowcount:
                    conn.rollback()
                    return jsonify({'error':'Звонок уже завершён'}), 409
            cur.execute("""
                INSERT INTO app_private.call_signals(call_id,sender_id,signal_type,payload)
                VALUES (%s,%s,%s,%s::jsonb)
            """,(call_id,current_user['id'],kind,json.dumps(payload)))
            conn.commit()
            return jsonify({'success':True})
        after=request.args.get('after',0,type=int)
        cur.execute("""
            SELECT id,signal_type,payload FROM app_private.call_signals
            WHERE call_id=%s AND sender_id<>%s AND id>%s
            ORDER BY id ASC LIMIT 100
        """,(call_id,current_user['id'],after))
        signals=[{'id':r['id'],'type':r['signal_type'],'payload':r['payload']} for r in cur.fetchall()]
        cur.execute("SELECT status FROM app_private.call_sessions WHERE id=%s",(call_id,))
        status=cur.fetchone()['status']
        conn.commit()
        return jsonify({'signals':signals,'status':status})
    finally:
        conn.close()


@app.route('/api/calls/<call_id>/status', methods=['POST'])
def api_call_status(call_id):
    current_user=session.get('user')
    if not current_user:
        return jsonify({'error':'Unauthorized'}),401
    data=request.get_json(silent=True) or {}
    status=data.get('status')
    if status not in ('active','rejected','ended'):
        return jsonify({'error':'Invalid status'}),400
    conn=get_db_connection()
    try:
        cur=conn.cursor()
        ensure_call_schema(cur)
        cur.execute("""
            UPDATE app_private.call_sessions SET status=%s,updated_at=NOW()
            WHERE id=%s AND (caller_id=%s OR recipient_id=%s)
        """,(status,call_id,current_user['id'],current_user['id']))
        changed=cur.rowcount
        conn.commit()
        return jsonify({'success':bool(changed)})
    finally:
        conn.close()


@app.route('/send', methods=['POST'])
def send_message():
    current_user = session.get('user')
    if not current_user:
        return jsonify({"error": "Unauthorized"}), 401
    try:
        recipient_id = int(request.form.get('recipient_id') or 0)
    except (TypeError, ValueError):
        return jsonify({"error": "Получатель не найден"}), 400
    content = (request.form.get('content') or '').strip()
    file = request.files.get('file')
    is_voice = request.form.get('message_kind') == 'voice'
    if recipient_id <= 0 or recipient_id == int(current_user['id']) or (not content and not (file and file.filename)):
        return jsonify({"error": "Пустое сообщение или неверный получатель"}), 400
    if is_voice and (not file or not file.filename):
        return jsonify({"error": "Голосовая запись не найдена"}), 400

    waveform = []
    if is_voice:
        try:
            raw_waveform = json.loads(request.form.get('voice_waveform') or '[]')
            if isinstance(raw_waveform, list):
                waveform = [round(max(0.0, min(1.0, float(value))), 4) for value in raw_waveform[:180]]
        except (TypeError, ValueError, json.JSONDecodeError):
            waveform = []
    try:
        voice_duration = max(0.0, min(1800.0, float(request.form.get('voice_duration') or 0))) if is_voice else None
    except (TypeError, ValueError):
        voice_duration = None

    file_url = ''
    file_type = 'text'
    if file and file.filename:
        if supabase is None:
            return jsonify({"error": "Хранилище файлов не настроено. Сообщение не отправлено."}), 503
        mime_type = (file.content_type or 'application/octet-stream').split(';', 1)[0].strip().lower()
        file_bytes = file.read()
        if not file_bytes:
            return jsonify({"error": "Выбран пустой файл."}), 400
        max_size = 15 * 1024 * 1024 if is_voice else 24 * 1024 * 1024
        if len(file_bytes) > max_size:
            return jsonify({"error": "Файл слишком большой для отправки."}), 413
        safe_name = secure_filename(file.filename)
        source_ext = safe_name.rsplit('.', 1)[1].lower() if '.' in safe_name else ''
        allowed_exts = {'webm','ogg','opus','m4a','mp3','wav','aac','mp4','mov','m4v','avi','png','jpg','jpeg','gif','webp','pdf','doc','docx','txt'}
        ext_by_mime = {
            'audio/webm':'webm','audio/ogg':'ogg','audio/mp4':'m4a','audio/mpeg':'mp3',
            'audio/wav':'wav','audio/x-wav':'wav','audio/aac':'aac','video/mp4':'mp4',
            'video/quicktime':'mov','image/jpeg':'jpg','image/png':'png','image/webp':'webp',
            'image/gif':'gif'
        }
        extension = ext_by_mime.get(mime_type) or (source_ext if source_ext in allowed_exts else 'bin')
        unique_filename = f"{'voice' if is_voice else 'msg'}_{uuid.uuid4().hex}.{extension}"
        try:
            supabase.storage.from_('uploads').upload(
                path=unique_filename, file=file_bytes,
                file_options={"content-type": mime_type, "cache-control": "31536000"}
            )
            file_url = supabase.storage.from_('uploads').get_public_url(unique_filename)
            if not file_url:
                raise RuntimeError("Storage returned an empty public URL")
        except Exception as exc:
            app.logger.exception("Message attachment upload failed (type=%s, mime=%s, size=%s)", type(exc).__name__, mime_type, len(file_bytes))
            detail = str(exc).lower()
            if 'exceed_storage_size_quota' in detail or 'quota' in detail or '402' in detail:
                error_text = "Хранилище переполнено: Supabase не принимает новые файлы. Сообщение не отправлено."
            elif 'row-level security' in detail or 'accessdenied' in detail or '403' in detail:
                error_text = "Хранилище запретило загрузку файла. Правила доступа не разрешили этот тип файла."
            else:
                error_text = "Не удалось сохранить голосовое сообщение. Оно не отправлено." if is_voice else "Не удалось загрузить вложение. Сообщение не отправлено."
            return jsonify({"error": error_text}), 502

        if is_voice:
            file_type = 'voice'
        elif mime_type.startswith('image/') or extension in {'png','jpg','jpeg','gif','webp'}:
            file_type = 'image'
        elif mime_type.startswith('audio/') or extension in {'mp3','wav','m4a','ogg','aac','opus'}:
            file_type = 'audio'
        elif mime_type.startswith('video/') or extension in {'mp4','mov','m4v','avi'}:
            file_type = 'video'
        else:
            file_type = 'document'

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM blocks WHERE (blocker_id=%s AND blocked_id=%s) OR (blocker_id=%s AND blocked_id=%s)",
                    (current_user['id'], recipient_id, recipient_id, current_user['id']))
        if cur.fetchone():
            conn.rollback()
            return jsonify({"error": "Отправка сообщений этому пользователю недоступна."}), 403
        cur.execute("""
            INSERT INTO messages
                (sender_id, recipient_id, content, file_url, file_type, voice_waveform, voice_duration)
            VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s)
            RETURNING id, created_at
        """, (current_user['id'], recipient_id, content, file_url, file_type, json.dumps(waveform), voice_duration))
        message_row = cur.fetchone()
        cur.execute("SELECT id, username, name, avatar_url FROM users WHERE id=%s", (current_user['id'],))
        sender_row = cur.fetchone() or current_user
        conn.commit()
    finally:
        conn.close()

    notification_body = content or {
        'image': 'Отправлено фото', 'video': 'Отправлено видео', 'audio': 'Отправлено аудио',
        'voice': 'Новое голосовое сообщение', 'document': 'Отправлен файл'
    }.get(file_type, 'Вам пришло новое сообщение')
    send_android_message_push(recipient_id, message_row['id'], sender_row, notification_body)
    return jsonify({"success": True, "id": message_row['id'], "file_url": file_url, "file_type": file_type,
                    "created_at": serialize_message(message_row)['created_at']}), 200

@app.route('/earn_gon', methods=['POST'])
def earn_gon():
    current_user = session.get('user')
    if not current_user:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json()
    score = data.get('score', 0)
    earned_gon = score // 10

    if earned_gon > 0:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("UPDATE users SET balance = balance + %s WHERE id = %s", (earned_gon, current_user['id']))
        conn.commit()
        
        cur.execute("SELECT balance FROM users WHERE id = %s", (current_user['id'],))
        updated_user = cur.fetchone()
        
        cur.close()
        conn.close()

        session['user']['balance'] = updated_user['balance']
        return jsonify({"success": True, "earned": earned_gon, "new_balance": updated_user['balance']})

    return jsonify({"success": True, "earned": 0})

@app.route('/logout')
def logout():
    current_user = session.get('user')
    if current_user:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("UPDATE users SET status = 'Не в сети' WHERE id = %s", (current_user['id'],))
        conn.commit()
        cur.close()
        conn.close()
    
    session.pop('user', None)
    return redirect(url_for('login'))

if __name__ == '__main__':
    app.run(debug=False)
