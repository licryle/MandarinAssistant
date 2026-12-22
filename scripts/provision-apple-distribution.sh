#!/usr/bin/env bash
# Provisions Apple Distribution signing for the CI App Store release job,
# entirely from Linux: RSA keypair + CSR -> Apple Distribution certificate
# via the App Store Connect API -> App Store provisioning profiles for the
# app and both extensions -> .p12 bundle for the macOS CI runner.
#
# This is the same flow xcross uses internally (asc_client.dart /
# appstoreconnect.dart), reimplemented with openssl + curl + jq so it can run
# on this NixOS host without the xcross device stack. Nothing is revoked:
# if the team's distribution certificate quota is full, the script stops and
# tells you which certificates hold it.
#
# Dependencies: openssl, curl, jq (nix shell -p nixpkgs#openssl nixpkgs#curl nixpkgs#jq)
# ASC credentials are read from ~/.config/xcross/appstoreconnect.json
# (issuerId, keyId, privateKeyPath) — the same key xcross uploads with.
set -euo pipefail

API="https://api.appstoreconnect.apple.com/v1"
CONFIG="${ASC_CONFIG:-$HOME/.config/xcross/appstoreconnect.json}"
OUT="/tmp/opencode/apple-distribution"
CHECK_ONLY=0
BUNDLE_IDS=(
  "net.vertex8.hskwidgetassist"
  "net.vertex8.hskwidgetassist.widget"
  "net.vertex8.hskwidgetassist.HskShareExtension"
)

usage() {
  cat >&2 <<USAGE
Usage: scripts/provision-apple-distribution.sh [options]

Options:
  --out <dir>        Output directory (default: $OUT)
  --check            Read-only: list distribution certificates and bundle ids,
                     then exit without creating anything.
  --bundle-ids <ids> Comma-separated bundle ids to issue App Store profiles
                     for (default: app + widget + share extension).
  --config <path>    ASC config json (default: $CONFIG)

Outputs under <out>:
  distribution-key.pem            RSA private key (secret — never commit)
  distribution-cert.pem           Apple Distribution certificate (leaf)
  distribution-cert-id.txt        ASC resource id of the certificate
  intermediate.pem                Issuer chain from the certificate's AIA
  distribution.p12                leaf + key for the CI keychain
  p12-password.txt                passphrase for distribution.p12 (mode 600)
  profiles/<bundle-id>.mobileprovision
  profiles.tar.gz                 the profiles, for the CI secret
  gh-secrets.sh                   ready-to-run 'gh secret set' commands
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --out) OUT="$2"; shift 2 ;;
    --check) CHECK_ONLY=1; shift ;;
    --bundle-ids) IFS=',' read -ra BUNDLE_IDS <<<"$2"; shift 2 ;;
    --config) CONFIG="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage; exit 2 ;;
  esac
done

for tool in openssl curl jq tar; do
  command -v "$tool" >/dev/null || { echo "missing dependency: $tool" >&2; exit 1; }
done
[[ -f "$CONFIG" ]] || { echo "ASC config not found: $CONFIG" >&2; exit 1; }

ISSUER_ID="$(jq -r .issuerId "$CONFIG")"
KEY_ID="$(jq -r .keyId "$CONFIG")"
P8_PATH="$(jq -r .privateKeyPath "$CONFIG")"
[[ -f "$P8_PATH" ]] || { echo "ASC API key not found: $P8_PATH" >&2; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

b64url() { openssl base64 -A | tr '+/' '-_' | tr -d '='; }

# ES256 JWT (JWS): header.payload.signature, signature = raw r||s (32+32
# bytes, left zero-padded). openssl dgst -sign emits DER SEQUENCE{r,s}; the
# coordinates are unwrapped and re-padded by hand.
mint_jwt() {
  local now exp header payload sig_input sig_der r s hex sig
  now="$(date +%s)"
  exp=$((now + 900))
  header="$(printf '{"alg":"ES256","kid":"%s","typ":"JWT"}' "$KEY_ID" | b64url)"
  payload="$(printf '{"iss":"%s","iat":%s,"exp":%s,"aud":"appstoreconnect-v1"}' \
    "$ISSUER_ID" "$now" "$exp" | b64url)"
  sig_input="$header.$payload"
  sig_der="$WORK/sig.der"
  printf '%s' "$sig_input" | openssl dgst -sha256 -sign "$P8_PATH" -out "$sig_der"
  r="$(openssl asn1parse -inform DER -in "$sig_der" \
    | sed -n 's/.*INTEGER[^:]*:[[:space:]]*//p' | head -1)"
  s="$(openssl asn1parse -inform DER -in "$sig_der" \
    | sed -n 's/.*INTEGER[^:]*:[[:space:]]*//p' | tail -1)"
  # DER integers drop leading zeros; pad each back to exactly 64 hex chars.
  r="$(printf '%064s' "$r" | tr ' ' '0')"
  s="$(printf '%064s' "$s" | tr ' ' '0')"
  hex="$r$s"
  sig="$(printf '%b' "$(sed 's/../\\x&/g' <<<"$hex")" | b64url)"
  printf '%s' "$header.$payload.$sig"
}

JWT="$(mint_jwt)"
if [[ -n "${ASC_DEBUG_JWT:-}" ]]; then
  printf '%s\n' "$JWT" >"$ASC_DEBUG_JWT"
fi

api() { # api GET|POST path [json-body-file]
  local method="$1" path="$2" body="${3:-}"
  local args=(-sSg -X "$method" -H "Authorization: Bearer $JWT" -H 'Content-Type: application/json')
  if [[ -n "$body" ]]; then args+=(-d @"$body"); fi
  curl "${args[@]}" "$API$path"
}

api_ok() { # validates the JSON on stdin; echoes it back or fails with Apple's error
  local resp
  resp="$(cat)"
  if ! jq -e . >/dev/null 2>&1 <<<"$resp"; then
    echo "Apple API returned non-JSON:" >&2
    printf '%s\n' "$resp" >&2
    return 1
  fi
  if jq -e '.errors' >/dev/null 2>&1 <<<"$resp"; then
    echo "Apple API error:" >&2
    jq -r '.errors[] | "  [\(.status // "?")] \(.code // "?"): \(.detail // .title // "?")"' <<<"$resp" >&2
    return 1
  fi
  printf '%s' "$resp"
}

echo "== ASC credentials: issuer $ISSUER_ID, key $KEY_ID"

# ------------------------------------------------------------------ check
echo
echo "== Distribution certificates on the team:"
CERTS="$(api GET "/certificates?filter[certificateType]=DISTRIBUTION,IOS_DISTRIBUTION&limit=200" | api_ok)"
echo "$CERTS" | jq -r '.data[]? | "  \(.attributes.name // "(unnamed)")  id=\(.id)  expires=\(.attributes.expirationDate // "?")"'
CERT_COUNT="$(jq '.data | length' <<<"$CERTS")"
echo "   ($CERT_COUNT certificate(s); Apple allows about three per team)"

echo
echo "== Bundle ids:"
declare -A BUNDLE_RESOURCE_IDS
for id in "${BUNDLE_IDS[@]}"; do
  RES="$(api GET "/bundleIds?filter[identifier]=$id" | api_ok)"
  RID="$(jq -r '.data[0].id // empty' <<<"$RES")"
  if [[ -n "$RID" ]]; then
    echo "  $id -> $RID"
    BUNDLE_RESOURCE_IDS[$id]="$RID"
  else
    echo "  $id -> NOT REGISTERED (will be registered on demand)"
    BUNDLE_RESOURCE_IDS[$id]=""
  fi
done

if [[ "$CHECK_ONLY" == "1" ]]; then
  echo
  echo "--check: done (nothing created)."
  exit 0
fi

mkdir -p "$OUT/profiles"
chmod 700 "$OUT"

# ------------------------------------------------------------- key + CSR
if [[ -f "$OUT/distribution-key.pem" ]]; then
  echo
  echo "== Reusing existing $OUT/distribution-key.pem"
else
  echo
  echo "== Generating RSA 2048 keypair + CSR"
  openssl genrsa -out "$OUT/distribution-key.pem" 2048 2>/dev/null
  chmod 600 "$OUT/distribution-key.pem"
fi
openssl req -new -key "$OUT/distribution-key.pem" \
  -subj "/CN=MandarinAssistant Distribution CI" -out "$WORK/csr.pem"

# ------------------------------------------------------------- certificate
if [[ -s "$OUT/distribution-cert.pem" ]]; then
  echo
  echo "== Reusing existing $OUT/distribution-cert.pem"
else
  echo
  echo "== Requesting Apple Distribution certificate"
  BODY="$WORK/cert-req.json"
  jq -n --rawfile csr "$WORK/csr.pem" \
    '{data:{type:"certificates",attributes:{certificateType:"DISTRIBUTION",csrContent:$csr}}}' >"$BODY"
  RESP="$(api POST /certificates "$BODY" | api_ok)"
  CERT_ID="$(jq -r '.data.id' <<<"$RESP")"
  jq -r '.data.attributes.certificateContent' <<<"$RESP" \
    | openssl base64 -d -A > "$WORK/cert.der"
  openssl x509 -inform DER -in "$WORK/cert.der" -out "$OUT/distribution-cert.pem"
  printf '%s\n' "$CERT_ID" > "$OUT/distribution-cert-id.txt"
  echo "   certificate id $CERT_ID"
  echo "   subject: $(openssl x509 -in "$OUT/distribution-cert.pem" -noout -subject | sed 's/^subject=//')"
  echo "   serial:  $(openssl x509 -in "$OUT/distribution-cert.pem" -noout -serial | sed 's/^serial=//')"
  openssl x509 -in "$OUT/distribution-cert.pem" -noout -dates | sed 's/^/   /'
fi

# The certificate resource id is needed for the profiles.
if [[ -s "$OUT/distribution-cert-id.txt" ]]; then
  CERT_ID="$(cat "$OUT/distribution-cert-id.txt")"
else
  # Cert pem exists but no recorded id: match it against the team's
  # distribution certificates by serial number (hex or decimal).
  SERIAL_HEX="$(openssl x509 -in "$OUT/distribution-cert.pem" -noout -serial | cut -d= -f2)"
  SERIAL_DEC=""
  SERIAL_DEC=$((16#$SERIAL_HEX)) 2>/dev/null || SERIAL_DEC=""
  RESP="$(api GET "/certificates?filter[certificateType]=DISTRIBUTION,IOS_DISTRIBUTION&limit=200" | api_ok)"
  CERT_ID="$(jq -r --arg h "$SERIAL_HEX" --arg d "$SERIAL_DEC" \
    '.data[] | select(((.attributes.serialNumber // -1 | tostring) == $h) or ((.attributes.serialNumber // -1 | tostring) == $d)) | .id' \
    <<<"$RESP" | head -1)"
  if [[ -z "$CERT_ID" ]]; then
    echo "Could not find the resource id of the reused certificate." >&2
    echo "Look it up at developer.apple.com > Certificates, Identifiers &" >&2
    echo "Profiles, then: printf '%s' <id> > $OUT/distribution-cert-id.txt" >&2
    exit 1
  fi
  printf '%s\n' "$CERT_ID" > "$OUT/distribution-cert-id.txt"
fi
echo "== Certificate resource id: $CERT_ID"

# ------------------------------------------------------------ intermediate
echo
echo "== Fetching issuer chain (AIA)"
AIA_URI="$(openssl x509 -in "$OUT/distribution-cert.pem" -noout -text \
  | awk '/CA Issuers/{sub(/^.*URI:[ ]*/,""); print; exit}')"
if [[ -z "$AIA_URI" ]]; then
  echo "   no AIA URI found; skipping (CI may still verify via Apple roots)" >&2
  : >"$OUT/intermediate.pem"
else
  echo "   $AIA_URI"
  curl -sS "$AIA_URI" -o "$WORK/intermediate.bin"
  if [[ "$(head -c 1 "$WORK/intermediate.bin")" == "M" ]]; then
    # PEM (starts with "-----BEGIN"); otherwise assume DER.
    cp "$WORK/intermediate.bin" "$OUT/intermediate.pem"
  else
    openssl x509 -inform DER -in "$WORK/intermediate.bin" -out "$OUT/intermediate.pem"
  fi
  openssl x509 -in "$OUT/intermediate.pem" -noout -subject | sed 's/^/   /'
fi

# ------------------------------------------------------------------- p12
echo
echo "== Building distribution.p12 (leaf + key)"
if [[ ! -f "$OUT/p12-password.txt" ]]; then
  openssl rand -hex 24 >"$OUT/p12-password.txt"
  chmod 600 "$OUT/p12-password.txt"
fi
P12_PASS="$(cat "$OUT/p12-password.txt")"
# NB: OpenSSL 3.x defaults to a modern PKCS12 (PBES2/PBKDF2/AES-256-CBC +
# SHA256 MAC) that macOS's Security framework REJECTS in `security import`,
# with the misleading error "MAC verification failed during PKCS12 import
# (wrong password?)". Force the legacy 3DES/SHA1 algorithms macOS accepts.
openssl pkcs12 -export \
  -inkey "$OUT/distribution-key.pem" \
  -in "$OUT/distribution-cert.pem" \
  -passout "pass:$P12_PASS" \
  -name "MandarinAssistant Distribution CI" \
  -certpbe PBE-SHA1-3DES -keypbe PBE-SHA1-3DES -macalg sha1 \
  -out "$OUT/distribution.p12"
chmod 600 "$OUT/distribution.p12"
echo "   wrote $OUT/distribution.p12"

# --------------------------------------------------------------- profiles
echo
echo "== Creating App Store profiles"
for id in "${BUNDLE_IDS[@]}"; do
  RID="${BUNDLE_RESOURCE_IDS[$id]:-}"
  if [[ -z "$RID" ]]; then
    echo "   registering bundle id $id"
    BODY="$WORK/bundle-req.json"
    jq -n --arg i "$id" '{data:{type:"bundleIds",attributes:{identifier:$i,name:$i,platform:"IOS"}}}' >"$BODY"
    RESP="$(api POST /bundleIds "$BODY" | api_ok)"
    RID="$(jq -r '.data.id' <<<"$RESP")"
  fi
  PROFILE="$OUT/profiles/$id.mobileprovision"
  if [[ -s "$PROFILE" ]]; then
    echo "   $id: keeping existing profile"
    continue
  fi
  BODY="$WORK/profile-req.json"
  jq -n --arg name "App Store $id" --arg rid "$RID" --arg cid "$CERT_ID" \
    '{data:{type:"profiles",
      attributes:{name:$name,profileType:"IOS_APP_STORE"},
      relationships:{
        bundleId:{data:{type:"bundleIds",id:$rid}},
        certificates:{data:[{type:"certificates",id:$cid}]}
      }}}' >"$BODY"
  RESP="$(api POST /profiles "$BODY" | api_ok)"
  jq -r '.data.attributes.profileContent' <<<"$RESP" | openssl base64 -d -A >"$PROFILE"
  echo "   $id: profile $(jq -r '.data.id' <<<"$RESP") -> $PROFILE"
done

# ------------------------------------------------------------- gh secrets
( cd "$OUT/profiles" && tar -czf "$OUT/profiles.tar.gz" ./*.mobileprovision )

{
  echo "#!/usr/bin/env bash"
  echo "# Generated $(date -u +%FT%TZ) — set repo secrets for the CI release job."
  echo "# Review, then run: bash $0"
  echo "set -euo pipefail"
  echo "REPO=\"\${REPO:-licryle/MandarinAssistant}\""
  echo "base64 -w0 \"$OUT/distribution.p12\" | gh secret set APPLE_DISTRIBUTION_P12 --repo \"\$REPO\""
  echo "printf '%s' \"$P12_PASS\" | gh secret set APPLE_DISTRIBUTION_P12_PASSWORD --repo \"\$REPO\""
  echo "base64 -w0 \"$OUT/profiles.tar.gz\" | gh secret set APPLE_PROFILES_TAR_GZ --repo \"\$REPO\""
  echo "base64 -w0 \"$OUT/intermediate.pem\" | gh secret set APPLE_CERT_INTERMEDIATE --repo \"\$REPO\""
  echo "gh secret set ASC_API_KEY_ID --repo \"\$REPO\" --body \"$KEY_ID\""
  echo "gh secret set ASC_API_ISSUER_ID --repo \"\$REPO\" --body \"$ISSUER_ID\""
  echo "base64 -w0 \"$P8_PATH\" | gh secret set ASC_API_KEY_P8 --repo \"\$REPO\""
  echo "# Firebase: run manually, the plist is gitignored on this host:"
  echo "#   base64 -w0 iosApp/hskwidget/GoogleService-Info.plist | gh secret set FIREBASE_GOOGLE_SERVICE_PLIST --repo \"\$REPO\""
} >"$OUT/gh-secrets.sh"
chmod 700 "$OUT/gh-secrets.sh"

echo
echo "== Done. Outputs in $OUT:"
ls -la "$OUT" "$OUT/profiles" | sed 's/^/  /'
echo
echo "Next: review $OUT/gh-secrets.sh, then run it (or the commands yourself)."
echo "Keep distribution-key.pem and distribution.p12 out of the repo — they are secrets."