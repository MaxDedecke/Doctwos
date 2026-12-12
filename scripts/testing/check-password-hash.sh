#!/bin/sh
# F-005: password_hash nur an den erlaubten Stellen (Tests dürfen prüfen, dass es nirgends auftaucht). Von der CI (Job no-password-leak) und der Testsuite genutzt.
hits=$(grep -rn "password_hash" backend parser packages frontend \
         --include="*.py" --include="*.ts" --include="*.tsx" \
         --exclude-dir=node_modules \
       | grep -v "^backend/core/passwords.py:" \
       | grep -v "^backend/api/auth.py:" \
       | grep -v "^backend/core/users.py:" \
       | grep -v "^packages/codena-models/codena_models/database.py:" \
       | grep -v "^backend/alembic/versions/" \
       | grep -v "^backend/tests/" \
       | grep -v "^parser/tests/" \
       | grep -v "^packages/[^/]*/build/" || true)
if [ -n "$hits" ]; then
  echo "password_hash an unerlaubter Stelle referenziert:"
  echo "$hits"
  exit 1
fi
