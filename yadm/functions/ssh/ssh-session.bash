#!/bin/bash
# Per-terminal checks for the SSH key and certificate.
# Assumes bootstrap_ssh_agent has already run. Sourced from ~/.common_profile.

DEFAULT_SSH_KEY="$HOME/.ssh/id_ed25519"

# Returns 0 if the default key's fingerprint is already in the agent
_ssh_key_loaded() {
  local fp
  [ -f "$DEFAULT_SSH_KEY.pub" ] || return 1
  fp=$(ssh-keygen -lf "$DEFAULT_SSH_KEY.pub" 2>/dev/null | awk '{print $2}')
  [ -n "$fp" ] && ssh-add -l 2>/dev/null | grep -qF "$fp"
}

ssh_session_init() {
  local local_tty=0 rc=0

  # Only a local interactive terminal may load keys or prompt for a cert
  if [ -t 0 ] && [ -z "${SSH_CONNECTION:-}" ]; then
    local_tty=1
  fi

  # Exit 2 means no agent is reachable
  ssh-add -l >/dev/null 2>&1 || rc=$?
  if [ "$rc" -eq 2 ]; then
    verbose_echo "No SSH agent reachable."
    return 1
  fi

  if [ "$local_tty" -eq 1 ]; then
    if [ -f "$DEFAULT_SSH_KEY" ] && ! _ssh_key_loaded; then
      ssh-add "$DEFAULT_SSH_KEY" 2>/dev/null || logger WARN "Could not add $DEFAULT_SSH_KEY"
    fi

    # Prunes expired certs, then returns non-zero if no valid cert remains
    if ! ensure_user_ssh_cert; then
      step-login || logger WARN "SSH certificate renewal failed"
    fi
  else
    # Forwarded agent: report only. Never prune or renew the laptop's agent.
    verify_agent_certs >/dev/null 2>&1 \
      || verbose_echo "No valid SSH certificate in the forwarded agent."
  fi

  return 0
}