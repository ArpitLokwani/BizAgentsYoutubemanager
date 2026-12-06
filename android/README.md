# BizAgents Creator for Android

This Android app opens the existing BizAgents web interface in a mobile WebView. It does not duplicate the AI or YouTube backend. The phone must be able to reach the machine running FastAPI.

## Run the backend on your network

From the project root, start FastAPI so other devices on the same network can reach it:

```sh
uvicorn backend.main:app --host 0.0.0.0 --port 8001
```

On the Android app's first screen, enter the computer's LAN address, for example `http://192.168.1.20:8001`. Find the computer's local IP in its network settings. Keep the computer and backend running while using the app.

For YouTube sign-in, the backend's configured OAuth redirect URL must match the Google OAuth client. A local-only `127.0.0.1` callback is not reachable from the phone's browser; sign in through the desktop first or configure a reachable HTTPS backend and matching OAuth redirect URI.

## Build the APK

Requirements: Android SDK platform 35, build-tools 35.0.0, and a JDK with `javac` and `keytool`.

```sh
./android/build-apk.sh
```

The debug-signed APK is written to `android/app/build/outputs/apk/debug/BizAgentsCreator.apk`. The generated debug keystore is for local installation and development, not Play Store publishing.
