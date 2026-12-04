#!/bin/bash

step-login() {
  #set -x
  username="${1:-$USER}"

  if [ ! "$username" = "pranav" ]; then
    principals=(
      "pranav"
      "person/pranav"
      "pranavmishra90"
    )
  else
    principals=(
			"$username"
			"machine/$username"
			"$username@$(hostname -f)"
			)
  fi

	principal_args=()
	for principal in "${principals[@]}"; do
			principal_args+=("--principal=$principal")
	done

  provisioner=""
  provisioner_password_file=""



  if [ -f "/etc/step-ca/secrets/machine-bootstrap-password" ] && [ ! "$username" = "pranav" ]; then
    provisioner="machine-bootstrap"
    provisioner_password_file="/etc/step-ca/secrets/machine-bootstrap-password"
  fi

  echo "Signing SSH certificate for user: $username with principals: ${principals[*]} and provisioner: $provisioner"

  if [ ! "$provisioner" = "machine-bootstrap" ]; then
    step ssh certificate --sign --force "${principal_args[@]}" --provisioner=$provisioner --provisioner-password-file=$provisioner_password_file --private-key ~/.ssh/id_ed25519 "$username" ~/.ssh/id_ed25519.pub
  else
    step ssh certificate --sign --force "${principal_args[@]}" --private-key ~/.ssh/id_ed25519 "$username" ~/.ssh/id_ed25519.pub
  fi

  step ssh inspect ~/.ssh/id_ed25519-cert.pub

  if [ -d /mnt/c/Users/pmish/.ssh ]; then
    echo "Copying SSH certificate to Windows path"
    cp ~/.ssh/id_ed25519-cert.pub /mnt/c/Users/pmish/.ssh/id_ed25519-cert.pub
  fi
}
