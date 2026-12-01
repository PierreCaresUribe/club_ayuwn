#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
revision='737ba8f885dc774b53b442759999a312c9461e4e'
sdk="${RUNNER_TEMP:-/tmp}/club-delivery-flutter"
export CI=true FLUTTER_SUPPRESS_ANALYTICS=true PUB_ENVIRONMENT=club_delivery
if [[ ! -d "$sdk/.git" ]]; then
  git init "$sdk"
  git -C "$sdk" remote add origin https://github.com/flutter/flutter.git
fi
git -C "$sdk" fetch --depth 1 origin refs/tags/3.47.8:refs/tags/3.47.8
git -C "$sdk" checkout --detach refs/tags/3.47.8
[[ "$(git -C "$sdk" rev-parse HEAD)" == "$revision" ]]
cd "$root/mobile"
"$sdk/bin/flutter" config --no-analytics
"$sdk/bin/flutter" pub get --enforce-lockfile
"$sdk/bin/flutter" build web --release --no-pub --no-wasm-dry-run \
  --pwa-strategy=none --no-web-resources-cdn --csp --dart-define=LOCAL_DEMO=true
mkdir -p "$root/distribution/public"
cp -a build/web/. "$root/distribution/public/"
"$sdk/bin/flutter" build apk --release --no-pub \
  --dart-define=API_BASE_URL=https://club-ayuwn.onrender.com
test -s "$root/distribution/public/index.html"
test -s "$root/distribution/public/main.dart.js"
test -s build/app/outputs/flutter-apk/app-release.apk
