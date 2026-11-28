#!/usr/bin/env bash
#
# Daily Google Drive to S3 Backup Launcher for Laptop
#
# Usage:
#   ./run_backup.sh            # Run regular backup
#   ./run_backup.sh --dry-run  # Simulate backup without modifying files
#
set -euo pipefail

# Ensure working directory is the script directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Verify rclone is installed
if ! command -v rclone &> /dev/null; then
    echo "Error: 'rclone' command not found in PATH. Please install rclone." >&2
    exit 1
fi

# Verify python3 is installed
if ! command -v python3 &> /dev/null; then
    echo "Error: 'python3' command not found in PATH." >&2
    exit 1
fi

echo "=== Starting Google Drive to S3 Backup ==="
echo "Working directory: $SCRIPT_DIR"
echo "Date: $(date)"

# Execute backup script
python3 backup.py "$@"

echo "=== Backup Process Completed ==="
