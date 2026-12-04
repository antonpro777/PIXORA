from flask import Flask, render_template, request, redirect, url_for, session, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import os
import re
import uuid
import psycopg2
from psycopg2.extras import RealDictCursor
from supabase import create_client, Client

app = Flask(__name__)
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
        SELECT DISTINCT u.id, u.username, u.name, u.status, u.is_admin, u.avatar_url,
            (SELECT COUNT(*) FROM messages unread
             WHERE unread.sender_id = u.id AND unread.recipient_id = %s
               AND unread.is_read = FALSE AND unread.is_deleted = FALSE) AS unread_count,
            (SELECT last.content FROM messages last
             WHERE (last.sender_id = u.id AND last.recipient_id = %s)
                OR (last.sender_id = %s AND last.recipient_id = u.id)
             ORDER BY last.id DESC LIMIT 1) AS last_message
        FROM users u
        JOIN messages m ON (u.id = m.sender_id OR u.id = m.recipient_id)
        WHERE (m.sender_id = %s OR m.recipient_id = %s) AND u.id != %s
          AND u.id NOT IN (SELECT blocked_id FROM blocks WHERE blocker_id = %s)
          AND %s NOT IN (SELECT blocked_id FROM blocks WHERE blocker_id = u.id)
    """, (current_user['id'], current_user['id'], current_user['id'], current_user['id'], current_user['id'], current_user['id'], current_user['id'], current_user['id']))
    users = cur.fetchall()

    active_recipient_id = request.args.get('to')
    active_recipient = None
    messages = []
    is_blocked = False

    if active_recipient_id:
        cur.execute("SELECT id, username, name, status, bio, is_admin, avatar_url FROM users WHERE id = %s", (active_recipient_id,))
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

    cur.close()
    conn.close()

    return render_template(
        'index.html',
        current_user=current_user,
        users=users,
        active_recipient=active_recipient,
        messages=messages,
        is_blocked=is_blocked
    )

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
               gift_instance_id::text AS gift_instance_id, gift_title, gift_rarity, gift_accent, gift_issue_number, gift_background
        FROM messages 
        WHERE id > %s AND ((sender_id = %s AND recipient_id = %s) OR (sender_id = %s AND recipient_id = %s))
        ORDER BY id ASC
    """, (last_id, current_user_id, recipient_id, recipient_id, current_user_id))
    new_messages = cur.fetchall()
    cur.close()
    conn.close()
    
    messages_data = []
    for msg in new_messages:
        messages_data.append({
            'id': msg['id'],
            'sender_id': msg['sender_id'],
            'recipient_id': msg['recipient_id'],
            'content': msg['content'],
            'is_deleted': msg['is_deleted'],
            'is_read': msg['is_read'],
            'file_url': msg['file_url'],
            'file_type': msg['file_type'],
            'gift_instance_id': msg.get('gift_instance_id'),
            'gift_title': msg.get('gift_title'),
            'gift_rarity': msg.get('gift_rarity'),
            'gift_accent': msg.get('gift_accent'),
            'gift_issue_number': msg.get('gift_issue_number'),
            'gift_background': msg.get('gift_background')
        })
        
    return jsonify({'messages': messages_data})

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
        return jsonify({'success': False}), 401
        
    data = request.get_json()
    msg_id = data.get('msg_id')
    
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        UPDATE messages 
        SET is_deleted = TRUE 
        WHERE id = %s AND sender_id = %s
    """, (msg_id, current_user['id']))
    conn.commit()
    cur.close()
    conn.close()
    
    return jsonify({'success': True})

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
    current_user = session.get('user')
    if not current_user:
        return jsonify({"users": []}), 401
    query = request.args.get('q', '').strip()
    if not query:
        return jsonify({"users": []})
    conn = get_db_connection()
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
          AND (u.username ILIKE %s OR u.name ILIKE %s)
          AND NOT EXISTS (
            SELECT 1 FROM blocks b
            WHERE (b.blocker_id = %s AND b.blocked_id = u.id)
               OR (b.blocker_id = u.id AND b.blocked_id = %s)
          )
        ORDER BY has_chat DESC, u.username ASC
        LIMIT 30
    """, (current_user['id'], current_user['id'], current_user['id'],
          f"%{query}%", f"%{query}%", current_user['id'], current_user['id']))
    users = cur.fetchall()
    cur.close()
    conn.close()
    return jsonify({"users": users})


@app.route('/search')
def search_users():
    current_user = session.get('user')
    if not current_user:
        return redirect(url_for('login'))

    query = request.args.get('q', '').strip()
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


@app.route('/api/gifts')
def api_gifts():
    current_user = session.get('user')
    if not current_user:
        return jsonify({"success": False, "error": "Войди в аккаунт"}), 401

    conn = get_db_connection()
    cur = conn.cursor()
    try:
        # One row per free REDK instance. The catalog displays each numbered
        # instance as its own card; ordinary gifts remain one row per series.
        cur.execute("""
            SELECT
                gs.slug AS series_slug,
                gs.title,
                gs.rarity,
                gs.price,
                gs.accent,
                gs.background,
                COUNT(*) OVER (PARTITION BY gs.slug)::integer AS available_count,
                gi.id::text AS id,
                gi.issue_number
            FROM gift_instances gi
            JOIN gift_series gs ON gs.slug = gi.series_slug
            WHERE gs.enabled = TRUE
              AND gs.rarity = 'REDK'
              AND gi.owner_id IS NULL

            UNION ALL

            SELECT
                gs.slug AS series_slug,
                gs.title,
                gs.rarity,
                gs.price,
                gs.accent,
                gs.background,
                1::integer AS available_count,
                NULL::text AS id,
                gs.minted_count + 1 AS issue_number
            FROM gift_series gs
            WHERE gs.enabled = TRUE
              AND gs.rarity = 'Обычный'

            ORDER BY price ASC, series_slug ASC, issue_number ASC
        """)
        available = cur.fetchall()

        cur.execute("""
            SELECT gi.id::text AS id, gi.series_slug, gi.issue_number,
                   gs.title, gs.rarity, gs.price, gs.accent, gs.background
            FROM gift_instances gi
            JOIN gift_series gs ON gs.slug = gi.series_slug
            WHERE gi.owner_id = %s
            ORDER BY gi.acquired_at DESC NULLS LAST, gi.minted_at DESC
            LIMIT 100
        """, (current_user['id'],))
        owned = cur.fetchall()

        print(f"[gift-catalog] user={current_user['id']} available={len(available)} owned={len(owned)}")
        return jsonify({"success": True, "available": available, "owned": owned}), 200, {
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"
        }
    except Exception as error:
        conn.rollback()
        app.logger.exception("Gift catalog query failed")
        return jsonify({"success": False, "error": "Ошибка базы каталога: " + str(error)}), 500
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
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        if series_slug:
            cur.execute("""
                SELECT slug, title, rarity, price, accent, background, supply_limit, minted_count
                FROM gift_series WHERE slug = %s AND enabled = true
                FOR UPDATE
            """, (series_slug,))
            series = cur.fetchone()
            if not series:
                conn.rollback()
                return jsonify({"success": False, "error": "Подарок не найден"}), 404
            if series['rarity'] == 'Обычный':
                issue_number = int(series['minted_count']) + 1
                cur.execute("""
                    UPDATE gift_series SET minted_count = minted_count + 1
                    WHERE slug = %s RETURNING minted_count
                """, (series_slug,))
                cur.execute("""
                    INSERT INTO gift_instances(series_slug, serial_number, issue_number, owner_id, acquired_at)
                    VALUES (%s, %s, %s, %s, now()) RETURNING id
                """, (series_slug, issue_number, issue_number, current_user['id']))
                created = cur.fetchone()
                gift = {"id": created['id'], "price": series['price'], "title": series['title']}
            else:
                conn.rollback()
                return jsonify({"success": False, "error": "Для этого подарка выбери конкретный экземпляр"}), 400
        else:
            if not instance_id:
                conn.rollback()
                return jsonify({"success": False, "error": "Подарок не выбран"}), 400
            cur.execute("""
                SELECT gi.id, gi.series_slug, gs.price, gs.title, gs.rarity
                FROM gift_instances gi
                JOIN gift_series gs ON gs.slug = gi.series_slug
                WHERE gi.id = %s AND gi.owner_id IS NULL
                FOR UPDATE OF gi
            """, (instance_id,))
            gift = cur.fetchone()
            if not gift:
                conn.rollback()
                return jsonify({"success": False, "error": "Этот экземпляр уже забрали"}), 409
            cur.execute("""
                UPDATE gift_instances SET owner_id = %s, acquired_at = now()
                WHERE id = %s AND owner_id IS NULL
            """, (current_user['id'], instance_id))
            if cur.rowcount != 1:
                conn.rollback()
                return jsonify({"success": False, "error": "Экземпляр уже купили"}), 409

        cur.execute("""
            UPDATE users SET balance = balance - %s
            WHERE id = %s AND balance >= %s
            RETURNING balance
        """, (gift['price'], current_user['id'], gift['price']))
        user_row = cur.fetchone()
        if not user_row:
            conn.rollback()
            return jsonify({"success": False, "error": "Не хватает GUN"}), 400
        conn.commit()
        session['user']['balance'] = user_row['balance']
        return jsonify({"success": True, "new_balance": user_row['balance'], "title": gift['title']})
    except Exception:
        conn.rollback()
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
            SELECT * FROM blocks
            WHERE (blocker_id = %s AND blocked_id = %s)
               OR (blocker_id = %s AND blocked_id = %s)
        """, (current_user['id'], recipient_id, recipient_id, current_user['id']))
        if cur.fetchone():
            conn.rollback()
            return jsonify({"success": False, "error": "Нельзя отправить подарок этому пользователю"}), 403
        cur.execute("""
            SELECT gi.id, gi.issue_number, gs.title, gs.rarity, gs.accent, gs.background
            FROM gift_instances gi
            JOIN gift_series gs ON gs.slug = gi.series_slug
            WHERE gi.id = %s AND gi.owner_id = %s
            FOR UPDATE OF gi
        """, (instance_id, current_user['id']))
        gift = cur.fetchone()
        if not gift:
            conn.rollback()
            return jsonify({"success": False, "error": "Подарок не найден в твоей коллекции"}), 404
        cur.execute("""
            UPDATE gift_instances SET owner_id = %s, acquired_at = now()
            WHERE id = %s AND owner_id = %s
        """, (recipient_id, instance_id, current_user['id']))
        cur.execute("""
            INSERT INTO messages
              (sender_id, recipient_id, content, file_url, file_type,
               gift_instance_id, gift_title, gift_rarity, gift_accent, gift_issue_number, gift_background)
            VALUES (%s, %s, %s, '', 'gift', %s, %s, %s, %s, %s, %s)
            RETURNING id
        """, (current_user['id'], recipient_id, 'Подарок: ' + gift['title'],
              instance_id, gift['title'], gift['rarity'], gift['accent'], gift['issue_number'], gift['background']))
        message = cur.fetchone()
        conn.commit()
        return jsonify({"success": True, "message_id": message['id'], "recipient": username})
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()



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

    cur.close()
    conn.close()

    if not profile_user:
        return "Пользователь не найден", 404

    return render_template('profile.html', current_user=current_user, profile_user=profile_user, is_blocked=is_blocked)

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
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')

        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE username = %s", (username,))
        user = cur.fetchone()
        
        if user and check_password_hash(user['password_hash'], password):
            cur.execute("UPDATE users SET status = 'В сети', last_active = CURRENT_TIMESTAMP WHERE id = %s", (user['id'],))
            conn.commit()
            
            session['user'] = {
                'id': user['id'],
                'name': user['name'],
                'username': user['username'],
                'balance': user.get('balance', 0),
                'is_admin': user.get('is_admin', False),
                'avatar_url': user.get('avatar_url', '')
            }
            cur.close()
            conn.close()
            return redirect(url_for('index'))
            
        cur.close()
        conn.close()
        return render_template('login.html', error="Неверное имя пользователя или пароль."), 401

    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        if 'terms_agree' not in request.form:
            return "Ошибка: Вы должны согласиться с Политикой конфиденциальности и Условиями использования.", 400

        name = request.form.get('name')
        username = request.form.get('username')
        password = request.form.get('password')

        if not re.match("^[A-Za-z0-9_]+$", username):
            return "Ошибка: Юзернейм должен содержать только латинские буквы, цифры и знак подчеркивания.", 400

        password_hash = generate_password_hash(password)

        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO users (name, username, password_hash, status, balance, bio, last_active, is_admin, avatar_url) VALUES (%s, %s, %s, 'В сети', 0, '', CURRENT_TIMESTAMP, FALSE, '')",
                (name, username, password_hash)
            )
            conn.commit()
            cur.close()
            conn.close()
            return redirect(url_for('login'))
        except Exception:
            return render_template('register.html', error="Не удалось создать аккаунт. Возможно, это имя пользователя уже занято. Проверь данные и попробуй ещё раз."), 400

    return render_template('register.html')

@app.route('/send', methods=['POST'])
def send_message():
    current_user = session.get('user')
    if not current_user:
        return "Unauthorized", 401

    recipient_id = request.form.get('recipient_id')
    content = request.form.get('content', '')
    file = request.files.get('file')

    if not recipient_id or (not content and not file):
        return "Bad Request", 400

    file_url = ''
    file_type = 'text'

    if file and file.filename != '':
        filename = secure_filename(file.filename)
        file_ext = filename.rsplit('.', 1)[1].lower() if '.' in filename else ''
        unique_filename = f"msg_{uuid.uuid4()}_{filename}"
        
        file_bytes = file.read()
        try:
            supabase.storage.from_('uploads').upload(
                path=unique_filename,
                file=file_bytes,
                file_options={"content-type": file.content_type}
            )
            file_url = supabase.storage.from_('uploads').get_public_url(unique_filename)
        except Exception as e:
            print(f"Ошибка загрузки файла в Supabase: {e}")

        if file_ext in ['png', 'jpg', 'jpeg', 'gif']:
            file_type = 'image'
        else:
            file_type = 'document'

    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("SELECT * FROM blocks WHERE (blocker_id = %s AND blocked_id = %s) OR (blocker_id = %s AND blocked_id = %s)", 
                (current_user['id'], recipient_id, recipient_id, current_user['id']))
    if cur.fetchone():
        cur.close()
        conn.close()
        return "Blocked", 403

    cur.execute(
        "INSERT INTO messages (sender_id, recipient_id, content, file_url, file_type) VALUES (%s, %s, %s, %s, %s) RETURNING id",
        (current_user['id'], recipient_id, content, file_url, file_type)
    )
    message_row = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()

    return jsonify({"success": True, "id": message_row['id']}), 200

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
