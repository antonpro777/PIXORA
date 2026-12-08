# PIXORA desktop and mobile shells

The repository contains two native host projects:

- `android/` — Android WebView application. It opens the deployed PIXORA web client and bridges camera, microphone and document/media selection to Android permissions and the system picker.
- `windows/` — Windows desktop WebView2 application. It opens the same deployed client in a resizable native window and handles camera/microphone permission prompts.

## Build outputs

GitHub Actions builds the Android debug APK and Windows x64 self-contained application. Run the workflows from the Actions tab or push a change under the corresponding folder.

## Current integration boundary

These are native application shells around the existing web client, not independent native rewrites. Accounts, messages and chat UI continue to use the deployed Flask application and its database.

The Android client uses a full-screen Android call notification (CallStyle on Android 12+) rather than integrating calls into the phone dialer's Telecom call log. Call signalling and WebRTC media still run through the web client after the native notification opens the app. Firebase credentials and real two-device tests are required before push delivery can be considered active. A signed Android release also requires an application signing key; CI produces a debug APK.


## Android incoming calls and push setup

The Android shell includes Firebase Cloud Messaging client support and native Android notifications for incoming messages and calls. Calls use Android CallStyle on Android 12+ and a high-priority full-screen call notification on older versions, with ringtone, vibration, lock-screen display, and caller avatar when available. The Android WebView registers its FCM device token with the Flask backend after sign-in. The Flask backend sends high-priority data-only FCM events; Android then builds the visible notification locally.

To activate delivery, configure these GitHub Actions repository secrets for the Android build:

- `FCM_PROJECT_ID`
- `FCM_APPLICATION_ID`
- `FCM_API_KEY`
- `FCM_SENDER_ID`

And these Vercel Production environment variables for server-side sending:

- `FIREBASE_PROJECT_ID`
- `FIREBASE_SERVICE_ACCOUNT_JSON` (the complete Firebase service-account JSON; keep it secret)

Without these Firebase project credentials, the APK can build but FCM tokens and background notifications will not work. The Firebase project ID, application ID, API key, and sender ID must all belong to the same Firebase Android app/package. The backend service-account JSON must belong to that same Firebase project. Real two-device testing is still required; reliable WebRTC connectivity across restrictive networks may also require a TURN relay.
