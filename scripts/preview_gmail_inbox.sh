#!/bin/sh
# macOS review only. Use the existing prepared, isolated November 27 restore.
set -eu
umask 077
APP=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
BASE=${JOBMITRA_REVIEW_PARENT:-$(dirname "$APP")}
MAIL="$BASE/jobmitra-email-intgration"
PREVIEW="$MAIL/runtime/intake-preview"
PG=/opt/homebrew/opt/postgresql@18/bin
PY="$BASE/sop-pipeline/.venv/bin/python"
SOCKET="/private/tmp/jobmitra-intake-preview-$(id -u)"
test -d "$PREVIEW/pg" && test -x "$PY" || { echo 'Missing local preview or Python environment'; exit 1; }
if lsof -nP -iTCP:8000 -sTCP:LISTEN; then echo 'Port 8000 already has an owner.'; exit 1; fi
mkdir -p "$SOCKET" "$APP/runtime/inbox-resumes"
test -O "$SOCKET" && test ! -L "$SOCKET" || exit 1
chmod 700 "$SOCKET"
if ! "$PG/pg_ctl" -D "$PREVIEW/pg" status >/dev/null; then
  "$PG/pg_ctl" -D "$PREVIEW/pg" -l "$PREVIEW/server.log" -o "-p 54833 -k $SOCKET -c listen_addresses='' -c shared_buffers=32MB" start
fi
test "$("$PG/psql" -XAt -h "$SOCKET" -p 54833 -U intake_preview -d inbox_review -c "select current_database()='inbox_review' and inet_server_addr() is null")" = t
cd "$APP"
exec env -i HOME="$HOME" PATH="$PATH" PYTHONPATH="$APP/src" PYTHONDONTWRITEBYTECODE=1 \
 JOBMITRA_DB_HOST="$SOCKET" JOBMITRA_DB_USER=intake_preview JOBMITRA_DB_NAME=inbox_review \
 JOBMITRA_DB_PORT=54833 JOBMITRA_DB_SSLMODE=disable JOBMITRA_DB_PASSWORD="" \
 JOBMITRA_LOCAL_V12=0 JOBMITRA_V12_BACKEND=postgresql JOBMITRA_V12_POSTGRES_DEVELOPMENT=true \
 JOBMITRA_ATS_V2_ENABLED=true JOBMITRA_UNIFIED_V12_ENABLED=true JOBMITRA_UNIFIED_V12_LOCAL_DIRECT_EDITING=true \
 JOBMITRA_GMAIL_ENABLED=false JOBMITRA_OFFICE_LAN_ENABLED=false JOBMITRA_REMOTE_ACCESS_ENABLED=false \
 JOBMITRA_V12_POSTGRES_SCHEMA=jobmitra_v12_dev_20261123_integration \
 JOBMITRA_ATS_V2_RESUME_STORAGE_ROOT="$APP/runtime/inbox-resumes" \
 JOBMITRA_CANDIDATE_INTAKE_ROOT="$MAIL/runtime/gmail_inbox" \
 JOBMITRA_GMAIL_INBOX_PREVIEW=true JOBMITRA_GMAIL_INBOX_SECRETS="$MAIL/secrets/gmail_inbox" \
 "$PY" -m uvicorn jobmitra.main:app --host 127.0.0.1 --port 8000 --no-access-log --no-proxy-headers
