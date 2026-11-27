#!/system/bin/sh
set -eu

ROOT="$HOME/OpenCode-Project"
DEST="$ROOT/control-center.py"
BIN_DIR="${PREFIX:-/data/data/com.termux/files/usr}/bin"
LAUNCHER="$BIN_DIR/sharoobai"

mkdir -p "$ROOT" "$BIN_DIR"

if [ ! -f "$ROOT/groq-rotator/groq_rotator.py" ]; then
  echo "ERROR: groq_rotator.py was not found at:"
  echo "  $ROOT/groq-rotator/groq_rotator.py"
  echo "Extract this bundle into the existing OpenCode-Project folder."
  exit 1
fi

if [ -f "$DEST" ]; then
  cp "$DEST" "$DEST.backup.$(date +%Y%m%d-%H%M%S)"
fi

cp "$(dirname "$0")/control-center.py" "$DEST"
chmod 700 "$DEST"

cat > "$LAUNCHER" <<'SH'
#!/system/bin/sh
exec python "$HOME/OpenCode-Project/control-center.py" "$@"
SH
chmod 700 "$LAUNCHER"

echo
echo "SHAROOB AI Control Center installed."
echo "Run this command from any Termux directory:"
echo
echo "  sharoobai"
echo
