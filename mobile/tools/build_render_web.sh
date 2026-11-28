#!/usr/bin/env bash
# Public frontend only. Never configure database, Flow or service-account keys here.
set -euo pipefail

web_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
flutter_revision='737ba8f885dc774b53b442759999a312c9461e4e'
flutter_sdk="${TMPDIR:-/tmp}/club-ayuwn-flutter-${flutter_revision}"
export CI=true
export FLUTTER_SUPPRESS_ANALYTICS=true
export PUB_ENVIRONMENT=club_ayuwn_render

if [[ ! -d "${flutter_sdk}/.git" ]]; then
    git init "${flutter_sdk}"
    git -C "${flutter_sdk}" remote add origin https://github.com/flutter/flutter.git
fi
git -C "${flutter_sdk}" fetch --depth 1 origin refs/tags/3.47.8:refs/tags/3.47.8
git -C "${flutter_sdk}" checkout --detach refs/tags/3.47.8
if [[ "$(git -C "${flutter_sdk}" rev-parse HEAD)" != "${flutter_revision}" ]]; then
    echo 'El SDK de Flutter no coincide con la revisión fijada.' >&2
    exit 1
fi

cd -- "${web_dir}"
"${flutter_sdk}/bin/flutter" config --no-analytics
"${flutter_sdk}/bin/flutter" pub get --enforce-lockfile
"${flutter_sdk}/bin/flutter" build web --release --no-pub \
    --no-wasm-dry-run --pwa-strategy=none --no-web-resources-cdn --csp \
    --dart-define=API_BASE_URL=https://club-ayuwn.onrender.com

# Source maps are unnecessary for the public demonstration.
if [[ ! -s build/web/index.html || ! -s build/web/main.dart.js ]]; then
    echo 'La compilación no produjo el portal completo.' >&2
    exit 1
fi
