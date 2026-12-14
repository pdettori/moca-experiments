# shellcheck shell=bash disable=SC2034 # sourced by experiments/e15-session-density/rig/lib.sh under E21_CONFIRM=1
# E21 confirmation pin (experiments/e21-fpr-order/CONFIRM.md): E20_MOCA_PIN (b17233c8, E21's moca) with the moca#1314
# commit (PR rossoctl/moca#1322, f6a372ef) cherry-picked on top, so the run differs from E21's only by the change
# under test. Not on rossoctl/moca: it is the fork branch e21/confirm-1314, hence the URL.
E21_CONFIRM_PIN=bd4d8224e43b52ef2517c6bdf502439ff7f3ad27
E21_CONFIRM_URL=https://github.com/pdettori/moca.git
