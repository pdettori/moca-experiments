# shellcheck shell=bash disable=SC2034  # E24_MOCA_PIN is read by the E15 rig's lib.sh (E24=1)
# experiments/e24-density-model/rig/e24-pins.sh -- the one moca main commit every E24 arm (e24-resident, e24-sbx,
# e24-lease, control) builds and runs from (SPEC §5, §8). Sourced by experiments/e15-session-density/rig/lib.sh under
# E24=1 (repo layout, or /srv/e15/src/e24/rig on the rig), never run; no side effects. E15_MOCA_PIN follows it, so the
# checkout ($E15_ROOT/moca-e24), the -e24 worker and null-responder, the relay, the guest agent and the snapshot leaf
# all come from this commit.
#
# E24_MOCA_PIN is a full 40-hex sha of moca main. The all-zero value below is a PLACEHOLDER: the controller must
# replace it with the main sha fixed at bring-up before any rig run (and record it in that commit's message). lib.sh
# e24_require_pin refuses to start setup.sh or rung.sh while it is the placeholder or is not a full sha.
E24_MOCA_PIN=0000000000000000000000000000000000000000
