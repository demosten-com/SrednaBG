#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 SrednaBG Contributors
#
# SrednaBG — contracts
#
# Proves `contracts/wire-v1.json` describes the REAL clients, not our belief
# about them, by decoding every fixture with the models as released.
#
# The Python gate in `client_contract.py` is a transcription of somebody
# else's parser. A transcription that nothing checks is a guess, and the fleet
# has no second line of defence — so for each published version this script
# checks the tag out into a git worktree, compiles a decoder from THAT tag's
# `Models.swift` + `ApiTypes.swift`, and asserts:
#
#   contracts/fixtures/compliant.json            -> decodes
#   contracts/fixtures/violation-*.json          -> fails, OR is tolerated
#   contracts/fixtures/version/*.json            -> same, for /api/version
#
# A violation the released client tolerates is not a lie, but it does mean the
# contract is stricter than necessary — the script prints those as TOLERATED so
# a human can decide whether to relax the rule. A *compliant* fixture that fails
# to decode is a hard error: the contract is too loose and the gate would wave
# through data that bricks the fleet.
#
# Swift only: an iOS decode failure loses the entire catalog, which is the
# outage that motivated this. Android's Gson tolerates nearly anything at parse
# time — its real exposure is MapLibre's render rule, which needs a device and
# is covered by `qa/scenarios/sync/zones_all_usable.py`.
#
# Usage:  bash contracts/verify_against_clients.sh [tag ...]
#         (defaults to every published version in manifest.json)

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
WORKTREES="$(mktemp -d)"
trap 'cd "$REPO" && for w in "$WORKTREES"/*; do [ -d "$w" ] && git worktree remove --force "$w" 2>/dev/null || true; done; rm -rf "$WORKTREES"' EXIT

if ! command -v swift >/dev/null 2>&1; then
  echo "swift toolchain not found — run this on macOS with Xcode installed" >&2
  exit 2
fi

if [ $# -gt 0 ]; then
  TAGS=("$@")
else
  # No `mapfile` on macOS's bash 3.2 — read the list the portable way.
  TAGS=()
  while IFS= read -r line; do
    [ -n "$line" ] && TAGS+=("$line")
  done < <(python3 -c "
import json, pathlib
m = json.loads(pathlib.Path('$HERE/manifest.json').read_text())
for c in m['clients']:
    print('v' + c['version'])
")
fi

# Checks one released tag. Runs in a subshell, so its FAILURES is its own; the
# exit status says whether there were any.
verify_tag() {
  local TAG="$1"
  FAILURES=0
  echo "=============================================================="
  echo "Verifying contract against released client $TAG"
  echo "=============================================================="
  WT="$WORKTREES/$TAG"

  MODELS="$WT/ios/Packages/SrednaBGCore/Sources/SrednaBGCore/Models.swift"
  APITYPES="$WT/ios/Packages/SrednaBGData/Sources/SrednaBGData/ApiTypes.swift"
  if [ ! -f "$MODELS" ] || [ ! -f "$APITYPES" ]; then
    echo "  !! $TAG has no Models.swift/ApiTypes.swift at the expected path" >&2
    return 1
  fi

  DRIVER="$WT/contract_check.swift"
  # Only the wire types are needed; strip anything referring to the engine.
  {
    echo "import Foundation"
    sed -n '/public struct ZoneEndpoint/,/^}/p;/public struct SpeedLimits/,/^}/p;/public struct Zone:/,/^}/p' "$MODELS"
    sed -n '/public struct ZonesResponse/,/^}/p' "$APITYPES"
    cat <<'SWIFT'

// Exit 0 = decoded, 1 = decode failed. The caller decides which is expected.
let path = CommandLine.arguments[1]
let data = try! Data(contentsOf: URL(fileURLWithPath: path))
let decoder = JSONDecoder()
decoder.keyDecodingStrategy = .convertFromSnakeCase
do {
    let r = try decoder.decode(ZonesResponse.self, from: data)
    // Mirror the unguarded subscripting the released map layer does, so a
    // malformed centerline point surfaces here rather than as a device crash.
    for z in r.zones where z.centerline.count >= 2 {
        for p in z.centerline where p.count < 2 { throw NSError(
            domain: "contract", code: 2,
            userInfo: [NSLocalizedDescriptionKey: "centerline point with \(p.count) coords in \(z.id)"]) }
    }
    print("decoded \(r.zones.count) zones")
    exit(0)
} catch {
    print("decode failed: \(error)")
    exit(1)
}
SWIFT
  } > "$DRIVER"

  # The version file has its own model, so it needs its own decoder.
  VERSION_DRIVER="$WT/contract_check_version.swift"
  {
    echo "import Foundation"
    sed -n '/public struct ZoneAttribution/,/^}/p;/public struct VersionResponse/,/^}/p' "$APITYPES"
    cat <<'SWIFT'

let data = try! Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))
let decoder = JSONDecoder()
decoder.keyDecodingStrategy = .convertFromSnakeCase
do {
    let v = try decoder.decode(VersionResponse.self, from: data)
    print("decoded version file, hash \(v.hash)")
    exit(0)
} catch {
    print("decode failed: \(error)")
    exit(1)
}
SWIFT
  } > "$VERSION_DRIVER"

  # Compile once per release instead of interpreting once per fixture. A driver
  # that does not compile must stop here: every "fails" fixture would otherwise
  # look as if the client had rejected it.
  swiftc -o "$WT/check_catalog" "$DRIVER" || return 1
  swiftc -o "$WT/check_version" "$VERSION_DRIVER" || return 1

  for FIXTURE in "$HERE"/fixtures/*.json "$HERE"/fixtures/version/*.json; do
    NAME="${FIXTURE#"$HERE"/fixtures/}"
    NAME="${NAME%.json}"
    [ "$NAME" = "expectations" ] && continue
    case "$NAME" in
      version/*) RUN="$WT/check_version" ;;
      *) RUN="$WT/check_catalog" ;;
    esac

    # `swift_decode` is either one outcome for every client, or an object keyed
    # by client version over a `default` — a release may deliberately change how
    # it handles a fixture without that meaning the rule went away.
    EXPECTED="$(python3 -c "
import json, pathlib
e = json.loads(pathlib.Path('$HERE/fixtures/expectations.json').read_text())
entry = e.get('$NAME')
if not entry:
    print('UNDECLARED')
else:
    d = entry['swift_decode']
    print(d if isinstance(d, str) else d.get('${TAG#v}', d['default']))
")"

    if "$RUN" "$FIXTURE" >/dev/null 2>&1; then ACTUAL="succeeds"; else ACTUAL="fails"; fi
    # 'tolerated' means "decodes, and the rule exists for a reason the Swift
    # decoder cannot see" — same observable outcome as 'succeeds'.
    [ "$EXPECTED" = "tolerated" ] && EXPECTED_RC="succeeds" || EXPECTED_RC="$EXPECTED"

    if [ "$EXPECTED" = "UNDECLARED" ]; then
      echo "  MISSING    $NAME has no entry in fixtures/expectations.json"
      FAILURES=$((FAILURES + 1))
    elif [ "$ACTUAL" = "$EXPECTED_RC" ]; then
      printf "  OK         %-46s %s on %s (as declared)\n" "$NAME" "$ACTUAL" "$TAG"
    else
      echo "  MISMATCH   $NAME: expected to $EXPECTED_RC on $TAG, actually $ACTUAL"
      echo "             The contract and the released client disagree. Either the"
      echo "             rule is wrong, or expectations.json is stale — do not"
      echo "             'fix' this by editing the expectation without checking."
      "$RUN" "$FIXTURE" 2>&1 | sed 's/^/               /'
      FAILURES=$((FAILURES + 1))
    fi
  done
  [ "$FAILURES" -eq 0 ]
}

# Worktrees are added one at a time (git locks), then the releases are checked
# side by side and reported in order.
for TAG in "${TAGS[@]}"; do
  git -C "$REPO" worktree add --detach --quiet "$WORKTREES/$TAG" "$TAG"
done
PIDS=()
for TAG in "${TAGS[@]}"; do
  ( verify_tag "$TAG" ) > "$WORKTREES/$TAG.log" 2>&1 &
  PIDS+=("$!")
done

FAILED=()
for i in "${!TAGS[@]}"; do
  wait "${PIDS[$i]}" || FAILED+=("${TAGS[$i]}")
  cat "$WORKTREES/${TAGS[$i]}.log"
done

echo
if [ "${#FAILED[@]}" -gt 0 ]; then
  echo "FAILED: contract/client mismatch on ${FAILED[*]}" >&2
  exit 1
fi
echo "Contract is consistent with every published client checked."
