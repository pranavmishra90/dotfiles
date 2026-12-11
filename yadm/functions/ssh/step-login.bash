#!/bin/bash

step-login() {
  username="${1:-$USER}"

  if [ "$username" = "pranav" ]; then
    principals=(
      "pranav"
      "person/pranav"
      "pranavmishra90"
      "62562712+pranavmishra90@users.noreply.github.com"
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

  # if [ -f "/etc/step-ca/secrets/machine-bootstrap-password" ]; then
  #   provisioner="machine-bootstrap"
  #   provisioner_password_file="/etc/step-ca/secrets/machine-bootstrap-password"
  # fi

  echo "Signing SSH certificate for user: $username with principals: ${principals[*]} and provisioner: $provisioner"

	ADDITIONAL_ARGS=(
		--comment="StepCA_${username}"
	)

  if [ "$provisioner" = "machine-bootstrap" ]; then
    step ssh certificate --sign --force "${principal_args[@]}" --provisioner=$provisioner --provisioner-password-file=$provisioner_password_file --private-key ~/.ssh/id_ed25519 "${ADDITIONAL_ARGS[@]}" "$username" ~/.ssh/id_ed25519.pub || return 1
  else
    step ssh certificate --sign --force "${principal_args[@]}" --private-key ~/.ssh/id_ed25519 "${ADDITIONAL_ARGS[@]}" "$username" ~/.ssh/id_ed25519.pub || return 1
  fi

  ssh-add ~/.ssh/id_ed25519-cert.pub || return 1
}

copy_ssh_cert_to_windows() {
	if [ -d /mnt/c/Users/pmish/.ssh ] && [ -f ~/.ssh/id_ed25519-cert.pub ]; then
		echo "Copying SSH certificate to Windows path"
		cp ~/.ssh/id_ed25519-cert.pub /mnt/c/Users/pmish/.ssh/id_ed25519-cert.pub
	fi
}
