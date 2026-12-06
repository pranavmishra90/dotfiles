#!/bin/bash

set -eo pipefail

### Example Usage
# CERT_NAME=testing123 DOMAIN_URL=testing123.int.mishracloud.com DURATION_YRS=0.5 ACCEPT_DEFAULTS=1 ~/.local/bin/gen-long-cert

# CERT_NAME=testing123
# DOMAIN_URL=testing123.int.mishracloud.com
# DURATION_YRS=0.6

generate_cert_inputs() {
  if [ -z "$CERT_NAME" ]; then
    read -p "Please enter the CERT_NAME: " CERT_NAME
  fi

  if [ -z "$DOMAIN_URL" ]; then
    read -p "Please enter the DOMAIN_URL: " DOMAIN_URL

		SANITIZED_DOMAIN_URL="${DOMAIN_URL//[^a-zA-Z0-9.\-:]/}"
		if [ -z "$SANITIZED_DOMAIN_URL" ]; then
			echo "Error: Invalid DOMAIN_URL"
			exit 1
		fi
  fi

  if [ -z "$ACCEPT_DEFAULTS" ]; then
    if [ -z "$DURATION_YRS" ]; then
      read -p "Please enter the duration in YRS [default: 1]: " DURATION_YRS
      if [ -z "$DURATION_YRS" ]; then
        DURATION_YRS=1
      fi
    fi
  else
		# Default duration is 1 week
    DURATION_YRS=0.01923
  fi
  # Convert years to hours and round down to an integer
  duration_hours=$(awk -v years="$DURATION_YRS" 'BEGIN { printf "%d", years * 365 * 24 }')

  # Concatenate the three values, each on its own line, then read them into SANS
  read -ra SANS <<< "$(hostname)
  $(hostname -f)
  $(hostname -s).int.mishracloud.com"

  # Now split the IP line separately and append
  read -ra IPSANS <<< "$(hostname -I)"
  SANS+=("${IPSANS[@]}")

  echo "Default SANs based on the current host:"
  for san in "${SANS[@]}"; do
    echo "  - $san"
  done


  if [ -z "$ACCEPT_DEFAULTS" ]; then
    read -p "Accept default SANs? (Y/n): " default_sans
    if [[ "$default_sans" =~ ^[Nn]$ ]]; then
      echo "Clearing SANS"
      SANS=()
    fi
  fi


  if [ -z "$ACCEPT_DEFAULTS" ]; then
    read -p "Do you want to add additional SANs? (y/N): " add_sans
  else
    add_sans="N"
  fi

  if [[ "$add_sans" =~ ^[Yy]$ ]]; then
    while true; do
      read -p "Enter additional SAN (leave empty to finish): " san
      if [ -z "$san" ]; then
        break
      fi
      SANS+=("$san")
    done
  fi

	SANITIZED_SANS=()
  for san in "${SANS[@]}"; do
    SANITIZED_SAN="${san//[^a-zA-Z0-9.\-:]/}"
    if [ -n "$SANITIZED_SAN" ]; then
      SANITIZED_SANS+=("$SANITIZED_SAN")
    fi
  done

  SAN_ARGS=()
  for san in "${SANITIZED_SANS[@]}"; do
    SAN_ARGS+=(--san "$san")
  done

  DEFAULT_OUTPUT_DIR="/etc/step/certs/$CERT_NAME"

  DEFAULT_OUTPUT_DIR="/etc/step/certs/$CERT_NAME"
  OUTPUT_DIR=${OUTPUT_DIR:-${DEFAULT_OUTPUT_DIR}}

  echo "Current output directory is: $OUTPUT_DIR"

  if [ -z "$ACCEPT_DEFAULTS" ]; then
    read -p "Is this output directory acceptable? (Y/n): " dir_ok
    if [[ "$dir_ok" =~ ^[Nn]$ ]]; then
      read -p "Please enter a new output directory: " OUTPUT_DIR
    fi
  fi

}

check_machine_bootstrap() {
  PROVISIONER_PASSWORD_FILE=${PROVISIONER_PASSWORD_FILE:-"/etc/step-ca/secrets/machine-bootstrap-password"}

  if [ ! -f "$PROVISIONER_PASSWORD_FILE" ]; then
    return 1
  fi
}

determine_provisioner() {

  if check_machine_bootstrap; then
    PROVISIONER="machine-bootstrap"

    # Even if the machine bootstrap provisioner is available, give the user an option to use a different provisioner
    if [ -z "$ACCEPT_DEFAULTS" ]; then
      read -p "Machine-bootstrap provisioner available. Use it? (Y/n): " default_provisioner
      if [[ "$default_provisioner" =~ ^[Nn]$ ]]; then
        PROVISIONER="pranavmishra@protonmail.com"
      fi
    fi
  else
    PROVISIONER="pranavmishra@protonmail.com"
  fi
  PROVISIONER_STRING=""

  if [ $PROVISIONER = "machine-bootstrap" ]; then
    PROVISIONER_STRING="--provisioner=$PROVISIONER --provisioner-password-file=$PROVISIONER_PASSWORD_FILE"
  fi

	if [ $PROVISIONER = "machine-bootstrap" ] && [ $duration_hours -gt 9000 ]; then
		echo "Machine-bootstrap provisioner cannot be used for extremely long-lived certificates. Reducing duration to 168h"
		duration_hours=168
	fi

  echo "$PROVISIONER_STRING"
}

test_write_output_dir() {
  echo "$DOMAIN_URL" > "$OUTPUT_DIR/.test_write_permission" || exit 1
  # cat "$OUTPUT_DIR/.test_write_permission" || exit 1
  cat "$OUTPUT_DIR/.test_write_permission" | grep -q "$DOMAIN_URL" || exit 1

  rm "$OUTPUT_DIR/.test_write_permission" || exit 1
}


generate_certs() {

  mkdir -p "$OUTPUT_DIR"
  test_write_output_dir || exit 1

  PROVISIONER_STRING="$(determine_provisioner)"

	STEP_COMMAND_STRING=$(printf "%s %s %s %s --not-after=%sh" "$DOMAIN_URL" "$OUTPUT_DIR/$CERT_NAME.crt" "$OUTPUT_DIR/$CERT_NAME.key" "$PROVISIONER_STRING" "$duration_hours")
	STEP_COMMAND_STRING+=" --san $DOMAIN_URL"
	for san in "${SANITIZED_SANS[@]}"; do
		STEP_COMMAND_STRING+=" --san $san"
	done

  if [ "$ACCEPT_DEFAULTS" ]; then
    STEP_COMMAND_STRING+=" --force"
  fi

	echo "Running command: step ca certificate $STEP_COMMAND_STRING"
	# step ca certificate $STEP_COMMAND_STRING || exit 1

  ls -lah "$OUTPUT_DIR"

}

echo "=================================================================="
echo "Generating Certificates using Step CA"
echo "=================================================================="
echo

# Gather inputs from the user variables are not set
generate_cert_inputs || exit 1

echo
echo
echo "=================================================================="
echo "Preparing to generate a certificate with the following details:"
echo "Certificate files to be generated: $CERT_NAME.crt and $CERT_NAME.key"
echo "Output directory: $OUTPUT_DIR"
echo "Domain URL and first SAN will be set to: $DOMAIN_URL"
echo "Validity: $DURATION_YRS years ($duration_hours hours)"
echo "Additional SANs: ${SANS[*]:-None}"
echo "=================================================================="
echo



if [ "$ACCEPT_DEFAULTS" ]; then
  generate_certs || exit 1
else
 # Generate the certificates if the user agrees
  echo -e "\e[32mWould you like to proceed with certificate generation? (Y/n):\e[0m"
  read proceed

  if [[ -z "$proceed" || "$proceed" =~ ^[Yy]$ ]]; then
    generate_certs || exit 1
  else
    echo "Certificate generation aborted."
    exit 0
  fi
fi

if [ -f "$OUTPUT_DIR/$CERT_NAME.crt" ] && [ -f "$OUTPUT_DIR/$CERT_NAME.key" ]; then
  echo ""
else
  if $OUTPUT_DIR/$CERT_NAME.crt | step certificate inspect --short > /dev/null 2>&1; then
    echo ""
  else
    echo "Certificate generation failed. Please check the error messages above."
    exit 1
  fi
fi

# Display the generated certificate details
echo
echo "=================================================================="
echo -e "\e[32mCertificate generation completed successfully!\e[0m"
echo "Certificate files are located in: $OUTPUT_DIR"
echo
echo "Certificate details:"
cat $OUTPUT_DIR/$CERT_NAME.crt | step certificate inspect --short
echo
echo "=================================================================="

