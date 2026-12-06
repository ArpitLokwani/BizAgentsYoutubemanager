#!/bin/bash
set -euo pipefail

ANDROID_SDK="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Library/Android/sdk}}"
BUILD_TOOLS="${ANDROID_BUILD_TOOLS:-35.0.0}"
PLATFORM="${ANDROID_PLATFORM:-35}"
ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="$ROOT_DIR/app"
BUILD_DIR="$ROOT_DIR/build"
APK_DIR="$APP_DIR/build/outputs/apk/debug"
TOOLS="$ANDROID_SDK/build-tools/$BUILD_TOOLS"
ANDROID_JAR="$ANDROID_SDK/platforms/android-$PLATFORM/android.jar"

for path in "$TOOLS/aapt2" "$TOOLS/d8" "$TOOLS/zipalign" "$TOOLS/apksigner" "$ANDROID_JAR"; do
    if [[ ! -e "$path" ]]; then
        echo "Missing Android build tool: $path" >&2
        exit 1
    fi
done

rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR/classes" "$BUILD_DIR/dex" "$APK_DIR"

"$TOOLS/aapt2" link \
    -o "$BUILD_DIR/resources.ap_" \
    -I "$ANDROID_JAR" \
    --manifest "$APP_DIR/src/main/AndroidManifest.xml" \
    --min-sdk-version 23 \
    --target-sdk-version 28 \
    --version-code 1 \
    --version-name 1.0.0

javac -source 8 -target 8 \
    -bootclasspath "$ANDROID_JAR" \
    -d "$BUILD_DIR/classes" \
    "$APP_DIR/src/main/java/com/bizagents/mobile/MainActivity.java"

"$TOOLS/d8" \
    --lib "$ANDROID_JAR" \
    --output "$BUILD_DIR/dex" \
    "$BUILD_DIR/classes/com/bizagents/mobile/MainActivity.class"

cp "$BUILD_DIR/resources.ap_" "$BUILD_DIR/app-unsigned.apk"
(
    cd "$BUILD_DIR/dex"
    zip -q "$BUILD_DIR/app-unsigned.apk" classes.dex
)

KEYSTORE="$ROOT_DIR/debug.keystore"
if [[ ! -f "$KEYSTORE" ]]; then
    keytool -genkeypair -keystore "$KEYSTORE" -storepass android \
        -alias androiddebugkey -keypass android -keyalg RSA -keysize 2048 \
        -validity 10000 -dname "CN=BizAgents Debug,O=BizAgents,C=US" >/dev/null 2>&1
fi

"$TOOLS/zipalign" -f -p 4 \
    "$BUILD_DIR/app-unsigned.apk" \
    "$BUILD_DIR/app-aligned.apk"

"$TOOLS/apksigner" sign \
    --ks "$KEYSTORE" \
    --ks-pass pass:android \
    --key-pass pass:android \
    --out "$APK_DIR/BizAgentsCreator.apk" \
    "$BUILD_DIR/app-aligned.apk"

"$TOOLS/apksigner" verify --verbose "$APK_DIR/BizAgentsCreator.apk"
echo "APK created: $APK_DIR/BizAgentsCreator.apk"
