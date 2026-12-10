#!/bin/sh

# Purpose: Start the SSH agent if it is not already running, and set the SSH_AUTH_SOCK environment variable.

# This script is intended to be sourced in ~/.common_profile (which is sourced by Bash or Zsh)
# Located at ~/yadm/scripts/ssh/start-ssh-agent.sh

# Save $0 at top level. Inside a zsh function, $0 is the function name, not the file.
start_ssh_agent_script=$0

# Decide once whether this file is being executed or sourced.
# zsh sets $0 to the file path when sourcing, so ZSH_EVAL_CONTEXT is needed:
# it is exactly "toplevel" only when the file is executed directly.
start_ssh_agent_executed=0
case "$start_ssh_agent_script" in
*start-ssh-agent.sh | *start-ssh-agent.bash)
  if [ -z "${ZSH_VERSION:-}" ] || [ "${ZSH_EVAL_CONTEXT:-}" = "toplevel" ]; then
    start_ssh_agent_executed=1
  fi
  ;;
esac

load_start_ssh_agent_lib() {
  if [ -n "${YADM_ROOT:-}" ] && [ -f "$YADM_ROOT/functions/ssh/start-ssh-agent.lib.bash" ]; then
    . "$YADM_ROOT/functions/ssh/start-ssh-agent.lib.bash"
    return $?
  fi

  case "$start_ssh_agent_script" in
  *start-ssh-agent.bash | *start-ssh-agent.sh)
    start_ssh_agent_script_dir=$(CDPATH= cd "$(dirname "$start_ssh_agent_script")" 2>/dev/null && pwd) || return 1
    start_ssh_agent_root=$(CDPATH= cd "$start_ssh_agent_script_dir/../.." 2>/dev/null && pwd) || return 1
    . "$start_ssh_agent_root/functions/ssh/start-ssh-agent.lib.bash"
    return $?
    ;;
  esac

  echo "ERROR: unable to resolve yadm root for start-ssh-agent" >&2
  return 1
}

if ! load_start_ssh_agent_lib; then
  return 1 2>/dev/null
  exit 1
fi

main() {
  start_ssh_agent_output_mode="verbose"

  while [ "$#" -gt 0 ]; do
    case "$1" in
    -q | --quiet)
      start_ssh_agent_output_mode="quiet"
      ;;
    -v | --verbose)
      start_ssh_agent_output_mode="verbose"
      ;;
    -h | --help)
      echo "Usage: ${start_ssh_agent_script##*/} [--quiet|--verbose]"
      return 0
      ;;
    *)
      echo "ERROR: unknown argument: $1" >&2
      return 1
      ;;
    esac
    shift
  done

  bootstrap_ssh_agent || return 1

  if [ "$start_ssh_agent_output_mode" = "verbose" ]; then
    echo "SSH_AUTH_SOCK=$SSH_AUTH_SOCK"
  fi
  return 0
}

is_executed_directly() {
  [ "$start_ssh_agent_executed" = 1 ]
}

if is_executed_directly; then
  main "$@"
  exit $?
fi