#!/bin/bash

# This file includes functions for managing the SSH agent and SSH certificates.
# It is intended to be sourced in ~/.common_profile (which is sourced by Bash or Zsh)


# Initialize file
#--------------------------------------------
YADM_ROOT="${YADM_ROOT:-$HOME/.yadm}"
source "$YADM_ROOT/functions/bash-logger.bash"

# If verbose_echo is not defined, use simple echo as a fallback
if ! command -v verbose_echo >/dev/null 2>&1; then
  verbose_echo() { echo "$@"; }
fi

LOG_FILE=/dev/null

# Functions
#--------------------------------------------

# Returns 0 if the key line $1 is an OpenSSH certificate
is_ssh_cert_line() {
  [[ "${1%% *}" == *-cert-v01@openssh.com ]]
}

get_agent_keys() {
  # Usage: get_agent_keys <variable_name>
  # Example: get_agent_keys CURRENT_SSH_AGENT_KEYS
  local name=$1
  local output rc line

  # Validate the name because it is used in eval
  [[ "$name" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || {
    echo "get_agent_keys: invalid variable name '$name'" >&2
    return 2
  }

  output=$(ssh-add -L 2>/dev/null)
  rc=$?

  eval "$name=()"

  if ((rc != 0)) || [[ "$output" == "The agent has no identities." ]]; then
    return "$rc"
  fi

  while IFS= read -r line; do
    eval "$name+=(\"\$line\")"
  done <<<"$output"
}

check_agent_user_cert() {
  local -a keys=()
  local key
  local LOG_FILE=/dev/null

  # Return code is ignored: an empty array covers both "no identities" and "no agent"
  get_agent_keys keys

  for key in "${keys[@]}"; do
    if [[ "$key" == "ssh-ed25519-cert-v01@openssh.com "* ]]; then
      verbose_echo "SSH certificate found in the agent."
      return 0
    fi
  done

  logger WARN "No SSH certificate found in the agent."
  return 1
}
# Returns 0 if the certificate in file $1 is expired, 1 if it is still valid
# (or has no expiry), and 2 if it can't be parsed.
check_ssh_cert_expired() {
  local cert_file=$1 valid_to epoch

  valid_to=$(ssh-keygen -L -f "$cert_file" 2>/dev/null \
    | sed -n 's/^[[:space:]]*Valid: from .* to \(.*\)$/\1/p')

  [[ -n "$valid_to" ]] || return 2
  [[ "$valid_to" == "forever" ]] && return 1

  epoch=$(date -d "$valid_to" +%s 2>/dev/null) || return 2
  (( epoch <= $(date +%s) ))
}

# Removes expired certificates from the agent. Plain keys are left alone.
prune_expired_user_certs() {
  local -a keys=()
  local key key_type tmp rc removed=0
  local LOG_FILE=/dev/null

  get_agent_keys keys || true

  for key in "${keys[@]}"; do
    key_type=${key%% *}
    [[ "$key_type" == *-cert-v01@openssh.com ]] || continue

    tmp=$(mktemp) || return 2
    printf '%s\n' "$key" > "$tmp"

    rc=0
    check_ssh_cert_expired "$tmp" || rc=$?

    case $rc in
      0)
        if ssh-add -d "$tmp" >/dev/null 2>&1; then
          logger INFO "Removed expired certificate: ${key##* }"
          removed=$((removed + 1))
        else
          logger WARN "Failed to remove expired certificate: ${key##* }"
        fi
        ;;
      2)
        logger WARN "Could not parse certificate; leaving it in the agent"
        ;;
    esac

    rm -f "$tmp"
  done

  verbose_echo "Removed $removed expired certificate(s)."
  return 0
}

# Returns 0 if the agent holds at least one certificate and all are valid,
# 1 if it holds none, and 2 if any are expired or unreadable.
verify_agent_certs() {
  local -a keys=()
  local key key_type tmp rc count=0 bad=0

  get_agent_keys keys || true

  for key in "${keys[@]}"; do
    key_type=${key%% *}
    [[ "$key_type" == *-cert-v01@openssh.com ]] || continue
    count=$((count + 1))

    tmp=$(mktemp) || return 2
    printf '%s\n' "$key" > "$tmp"

    rc=0
    check_ssh_cert_expired "$tmp" || rc=$?
    rm -f "$tmp"

    (( rc == 1 )) || bad=$((bad + 1))
  done

  (( count > 0 )) || return 1
  (( bad == 0 )) || return 2
  return 0
}

# Entry point: prune, then confirm the result.
ensure_user_ssh_cert() {
  prune_expired_user_certs

  if verify_agent_certs; then
    verbose_echo "Valid SSH certificate present in the agent."
    return 0
  fi

  logger WARN "No valid SSH certificate in the agent. A new one is needed."
  return 1
}