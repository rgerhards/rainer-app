#!/usr/bin/env bash
set -euo pipefail

app_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cache_dir="${XDG_CACHE_HOME:-$HOME/.cache}/rainer-lunch-android"
sdk_dir="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$cache_dir/sdk}}"
tools_dir="$sdk_dir/build-tools/35.0.0"
platform="$sdk_dir/platforms/android-35/android.jar"
output="${1:-$cache_dir/rainer-lunch.apk}"

if [[ ! -r "$platform" || ! -x "$tools_dir/aapt2" || ! -x "$tools_dir/d8" ||
      ! -x "$tools_dir/zipalign" || ! -x "$tools_dir/apksigner" ]]; then
    echo "Install Android SDK packages platforms;android-35 and build-tools;35.0.0, then set ANDROID_HOME." >&2
    exit 1
fi

if [[ -z "${LUNCH_ASSETS:-}" || ! -s "$LUNCH_ASSETS/ca.pem" ]]; then
    echo "Set LUNCH_ASSETS to the directory containing the server's public ca.pem." >&2
    exit 1
fi

mapfile -d '' -t sources < <(find "$app_dir/src" -name '*.java' -type f -print0)
if (( ${#sources[@]} == 0 )); then
    echo "No Java sources found under $app_dir/src." >&2
    exit 1
fi

work_dir="$(mktemp -d)"
trap 'rm -rf -- "$work_dir"' EXIT
mkdir -p "$work_dir/classes" "$work_dir/dex" "$work_dir/assets" "$cache_dir"
cp "$LUNCH_ASSETS/ca.pem" "$work_dir/assets/ca.pem"
cp "$app_dir/../health/static/health/weight-ocr.js" "$work_dir/assets/weight-ocr.js"

# These AARs contain Java code and resources. Link resources before compiling so
# Java and D8 see the R classes generated for the libraries' package names.
dependency_jars=()
compiled_resources=()
while read -r digest maven_path; do
    [[ -z "$digest" || "$digest" == \#* ]] && continue
    maven_path=${maven_path%$'\r'}
    artifact="$cache_dir/maven/$maven_path"
    if [[ ! -s "$artifact" ]] || ! printf '%s  %s\n' "$digest" "$artifact" | sha256sum --check --status; then
        (
            mkdir -p "$(dirname "$artifact")"
            download="$(mktemp "$artifact.XXXXXX")"
            trap 'rm -f -- "$download"' EXIT
            curl --fail --location --silent --show-error --retry 2 --connect-timeout 15 \
                --max-time 120 "https://dl.google.com/dl/android/maven2/$maven_path" -o "$download"
            printf '%s  %s\n' "$digest" "$download" | sha256sum --check --status || {
                echo "Checksum mismatch for $maven_path." >&2
                exit 1
            }
            mv -f -- "$download" "$artifact"
        )
    fi
    if [[ "$artifact" == *.jar ]]; then
        dependency_jars+=("$artifact")
        continue
    fi

    library="$work_dir/$(basename "$artifact" .aar)"
    mkdir "$library"
    unzip -q "$artifact" -d "$library"
    dependency_jars+=("$library/classes.jar")
    if [[ -d "$library/res" ]]; then
        "$tools_dir/aapt2" compile --dir "$library/res" -o "$library/resources.zip"
        compiled_resources+=("$library/resources.zip")
    fi
done < "$app_dir/dependencies.lock"

if [[ -d "$app_dir/res" ]]; then
    "$tools_dir/aapt2" compile --dir "$app_dir/res" -o "$work_dir/app-resources.zip"
    compiled_resources+=("$work_dir/app-resources.zip")
fi

"$tools_dir/aapt2" link -I "$platform" --manifest "$app_dir/AndroidManifest.xml" \
    -A "$work_dir/assets" --java "$work_dir/generated" \
    --extra-packages "androidx.coordinatorlayout:androidx.core:com.google.android.gms.base:com.google.android.gms.common" \
    -o "$work_dir/unsigned.apk" "${compiled_resources[@]}"

mapfile -d '' -t resource_sources < <(find "$work_dir/generated" -name 'R.java' -type f -print0)
printf -v classpath ':%s' "${dependency_jars[@]}"
javac -encoding UTF-8 --release 8 -classpath "$platform$classpath" \
    -d "$work_dir/classes" "${sources[@]}" "${resource_sources[@]}"
jar cf "$work_dir/classes.jar" -C "$work_dir/classes" .
"$tools_dir/d8" --lib "$platform" --min-api 26 \
    --output "$work_dir/dex" "$work_dir/classes.jar" "${dependency_jars[@]}"

zip -q -j "$work_dir/unsigned.apk" "$work_dir/dex"/*.dex
"$tools_dir/zipalign" -f 4 "$work_dir/unsigned.apk" "$work_dir/aligned.apk"

signing_dir="$cache_dir/debug"
key_alias=androiddebugkey
subject='CN=Android Debug,O=Rainer Mittagessen,C=DE'
if [[ "${LUNCH_PRIVATE_SIGNING:-0}" == 1 ]]; then
    signing_dir="$cache_dir/private"
    key_alias=rainerlunchpoc
    subject='CN=Rainer Mittagessen PoC'
fi

signing_key="$signing_dir/signing.p12"
password_file="$signing_dir/password"
(
    umask 077
    mkdir -p "$signing_dir"
    flock 9
    if [[ ! -s "$password_file" ]]; then
        if [[ -e "$signing_key" ]]; then
            echo "Signing password is missing for the existing key in $signing_dir." >&2
            exit 1
        fi
        if [[ "${LUNCH_PRIVATE_SIGNING:-0}" == 1 ]]; then
            openssl rand -hex 32 > "$password_file"
        else
            printf '%s\n' android > "$password_file"
        fi
    fi
    if [[ ! -s "$signing_key" ]]; then
        keytool -genkeypair -keystore "$work_dir/signing.p12" -storetype PKCS12 \
            -storepass:file "$password_file" -alias "$key_alias" -keyalg RSA -keysize 2048 \
            -validity 3650 -dname "$subject"
        mv "$work_dir/signing.p12" "$signing_key"
    fi
) 9>"$cache_dir/signing-key.lock"

"$tools_dir/apksigner" sign --ks "$signing_key" --ks-key-alias "$key_alias" \
    --ks-pass "file:$password_file" --v4-signing-enabled false \
    --out "$work_dir/rainer-lunch.apk" "$work_dir/aligned.apk"
"$tools_dir/apksigner" verify "$work_dir/rainer-lunch.apk"
mkdir -p "$(dirname "$output")"
cp "$work_dir/rainer-lunch.apk" "$output"
printf '%s\n' "$output"
