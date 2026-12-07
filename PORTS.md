# PIXORA desktop and mobile shells

The repository contains two native host projects:

- `android/` — Android WebView application. It opens the deployed PIXORA web client and bridges camera, microphone and document/media selection to Android permissions and the system picker.
- `windows/` — Windows desktop WebView2 application. It opens the same deployed client in a resizable native window and handles camera/microphone permission prompts.

## Build outputs

GitHub Actions builds the Android debug APK and Windows x64 self-contained application. Run the workflows from the Actions tab or push a change under the corresponding folder.

## Current integration boundary

These are native application shells around the existing web client, not independent native rewrites. Accounts, messages and chat UI continue to use the deployed Flask application and its database.

Background push delivery, custom Android notification-channel audio, native incoming-call UI, and WebRTC calling still require their server-side push/signalling services and platform credentials. They are not represented as complete by these shell projects. A signed Android release also requires an application signing key; the CI workflow currently produces a debug APK.
