#!/bin/bash

export LOG_FILE=/dev/null

source "$YADM_ROOT/functions/bash-logger.bash"

check_agent_user_cert() {
  CURRENT_SSH_PUBKEYS=$(ssh-add -L 2>/dev/null)
  echo "$CURRENT_SSH_PUBKEYS" | grep -q "ssh-ed25519-cert-v01@openssh.com"

  if [ $? -eq 0 ]; then
    verbose_echo "SSH certificate found in the agent."
    return 0  # SSH certificate found
  else
    logger WARN "No SSH certificate found in the agent."
    return 1  # No SSH certificate found
  fi

}

save_user_ssh_cert() {
  CURRENT_SSH_PUBKEYS=$(ssh-add -L 2>/dev/null)
  TEMP_CERT_FILE="/tmp/$(whoami)-ssh-cert.pub"

	# Clear the temp file if it exists
	if [ -f "$TEMP_CERT_FILE" ]; then
    rm "$TEMP_CERT_FILE"
  fi

	# Check if the agent has a user SSH certificate
  check_agent_user_cert > /dev/null 2>&1

  if [ $? -eq 0 ]; then
    FIRST_SSH_USER_CERT=$(echo "$CURRENT_SSH_PUBKEYS" | grep "ssh-ed25519-cert-v01@openssh.com" | head -n 1)

    # Save the user certificate to a temp file with the user's name, if it is different from an existing file
    if [ -f "$TEMP_CERT_FILE" ]; then
      EXISTING_CERT=$(cat "$TEMP_CERT_FILE")
      if [ "$EXISTING_CERT" != "$FIRST_SSH_USER_CERT" ]; then
        logger DEBUG "Updating SSH certificate in $TEMP_CERT_FILE"
        echo "$FIRST_SSH_USER_CERT" > "$TEMP_CERT_FILE"
      else
        verbose_echo "The certificate present in the agent is the same as the one in $TEMP_CERT_FILE. No update needed."
        return 0
      fi
    fi
    # If the temp file doesn't exist, create it
    if [ ! -f "$TEMP_CERT_FILE" ]; then
      logger DEBUG "Saving SSH certificate to $TEMP_CERT_FILE"
      echo "$FIRST_SSH_USER_CERT" > "$TEMP_CERT_FILE"
    fi
  fi
}

validate_user_ssh_cert() {
  TEMP_CERT_FILE="/tmp/$(whoami)-ssh-cert.pub"

  # If there is a SSH certificate in the agent, save it to a temp file and check if it needs renewal
  save_user_ssh_cert

  TEMP_CERT_FILE="/tmp/$(whoami)-ssh-cert.pub"

  # Non-zero exit codes are expected results here; `||` keeps set -e / ERR traps from aborting the script
  NEEDS_RENEWAL=0
  step ssh needs-renewal "$TEMP_CERT_FILE" 2>&1 || NEEDS_RENEWAL=$?

  if [ "$NEEDS_RENEWAL" = "1" ]; then
    echo "SSH certificate is valid and does not need renewal."
    return 0
  elif [ "$NEEDS_RENEWAL" = "0" ]; then
    logger WARN "SSH certificate needs renewal."
    return 1
  elif [ "$NEEDS_RENEWAL" = "2" ]; then
    logger WARN "Could not find the file at $TEMP_CERT_FILE"
    return 1
  else
    logger ERROR "An unexpected error occurred while checking the SSH certificate."
    return 1
  fi
}