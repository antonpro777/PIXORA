# PIXORA desktop and mobile shells

The repository contains two native host projects:

- `android/` — Android WebView application. It opens the deployed PIXORA web client and bridges camera, microphone and document/media selection to Android permissions and the system picker.
- `windows/` — Windows desktop WebView2 application. It opens the same deployed client in a resizable native window and handles camera/microphone permission prompts.

## Build outputs

GitHub Actions builds the Android debug APK and Windows x64 self-contained application. Run the workflows from the Actions tab or push a change under the corresponding folder.

## Current integration boundary

These are native application shells around the existing web client, not independent native rewrites. Accounts, messages and chat UI continue to use the deployed Flask application and its database.

Background push delivery, custom Android notification-channel audio, native incoming-call UI, and WebRTC calling still require their server-side push/signalling services and platform credentials. They are not represented as complete by these shell projects. A signed Android release also requires an application signing key; the CI workflow currently produces a debug APK.


## Android incoming calls and push setup

The Android shell now includes Firebase Cloud Messaging client support and native Android incoming-call notifications (Android CallStyle, ringtone channel, vibration, and full-screen intent permission handling). When a user signs in, the Android WebView registers its FCM device token with the Flask backend. The backend sends high-priority data-only call events so the native service can display the system call notification even when the app is backgrounded.

To activate delivery, configure these GitHub Actions repository secrets for the Android build:

- `FCM_PROJECT_ID`
- `FCM_APPLICATION_ID`
- `FCM_API_KEY`
- `FCM_SENDER_ID`

And these Vercel Production environment variables for server-side sending:

- `FIREBASE_PROJECT_ID`
- `FIREBASE_SERVICE_ACCOUNT_JSON` (the complete Firebase service-account JSON; keep it secret)

Without these Firebase project credentials, the Android project still builds, but it cannot obtain FCM tokens or deliver calls while the app is closed. The web call signalling still requires a foreground session, and real two-device WebRTC testing plus TURN relay configuration remain separate validation tasks.
