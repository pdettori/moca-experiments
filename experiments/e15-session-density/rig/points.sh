#!/usr/bin/env bash
# shellcheck disable=SC2034,SC2153  # E15_P_* are read by the sourcing scripts; E15_* come from lib.sh
# experiments/e15-session-density/rig/points.sh -- the points of SPEC §10.3: what each POINT replays, with which library, on
# which workspace template. Sourced after lib.sh (needs E15_ROOT, E15_SRC, E15_TEMPLATE), never run.
# Sourcing has no side effects. rung.sh, baseline.sh, classprobe.sh, ladder.sh and setup.sh use it.
#
#   e15_point POINT   sets, or returns 1 for an unknown POINT:
#     E15_P_ARMS          the arms the point runs (SPEC §10.3)
#     E15_P_CORPUS        corpus directory name under $E15_CORPORA
#     E15_P_LIBRARY       command library the driver replays
#     E15_P_TEMPLATE      workspace template image copied per session key
#     E15_P_TEMPLATE_STAMP  setup.sh's build stamp for that template (in $E15_STATE)
#     E15_P_IMAGE_MB      the template's size; the rung's SH_WORKSPACE_IMAGE_MB
#     E15_P_DATASET_MIB   /workspace/data.bin size in MiB (0: none)
#     E15_P_DATASET_SEED  data.bin's seed
#     E15_P_SCAN_CLASSES  classes whose calls open with the scan (driver --scan-classes; empty: none)
#     E15_P_SCAN_CMD      the scan, run ONCE per recorded call of those classes (driver --scan-cmd)
#     E15_P_FALLBACK      1: with no pooled runs of its own, the point may use the default point's
#                         N=1 baseline (rung.sh); 0 for default itself and for mem512
#     E15_P_FIXTURE       E20 only (E20=1; unset otherwise): the rootfs fixture of the point's E20 snapshot leaves
#                         (lib.sh worker_snapimg): baked at pycache-baked, orig at every other point
#     E15_P_PIN_KHZ       E24's pin2700 and E26's lowduty-pin2700 only (unset otherwise): the clock its rungs need, every cpufreq policy's
#                         scaling_min_freq = scaling_max_freq = this kHz (rung.sh refuses the rung otherwise)
#     E15_P_PROBE_CAP_MS  the class probe's cap on planned durations (classprobe.sh -> make_probe.py
#                         --cap-ms); set by the pycache points only, unset otherwise (classprobe.sh:
#                         30000, make_probe.py's own default)
#     E15_P_SETTINGS      the point's settings line (point name, corpus, library, template, image
#                         size, dataset, scan; then probe_cap_ms, probe_classes and pin_khz only where set); its
#                         sha256 is the point signature
#   e15_point_sig POINT   echo the point signature: sha256 of E15_P_SETTINGS. rung.sh records it in
#                         params.json/record.json, baseline.py in baseline.json, and rung.sh refuses
#                         a baseline whose point_sig is not the one it expects
#   e15_point_arms POINT  echo E15_P_ARMS, or return 1 for an unknown POINT
#   e15_templates         the distinct templates setup.sh builds, one POINT per line
#
# mem512 (memory pressure): the default point's corpus and library, with a 512 MiB incompressible
# data.bin in every workspace; each call of read, shell_read, search, test, interpreter or
# lint_check reads it once first (the driver's scan step). A resident VM's page cache keeps it
# after the first read; each SBX call reads it afresh. Its library and corpus hashes equal the
# default point's, so the point signature is what keeps the two points' baselines apart.
#
# pycache, pycache-low, pycache-d64, pycache-d768 (E17, experiments/e17-lease/SPEC.md; fresh-metal only, any other
# profile returns 1): E17's generated corpora and library (experiments/e17-lease/extract/pycache_corpus.py,
# experiments/e17-lease/workload/library.json), 1536 MiB workspaces with a D MiB dataset and the venv. pycache replays
# the 9.5% duty corpus, pycache-low the 1.5% one, both on the D=256 template; pycache-d64 and
# pycache-d768 replay the pycache corpus on the D=64 and D=768 templates. The templates
# (template-pycache-d<D>, stamp template-pycache-d<D>) are built by experiments/e17-lease/rig/bringup.sh, not
# setup.sh, so e15_templates is E15's. No fallback: each point needs its own baselines.
# Probe cap 120000 ms (E17 Task 5b): pycache's py_test runs ~62 s whatever it is planned at, so
# E15's 30 000 ms cap made its probe median +31 s. The cap is in these points' settings, so a
# baseline probed under another cap has another point_sig and rung.sh refuses it.
#
# squeeze (E17b, experiments/e17-lease/PLAN-E17B.md Task 9; E17B=1 and fresh-metal only, else returns 1):
# pycache-d768's workload (corpus pycache, D=768, the 1536 MiB template-pycache-d768, the E17 library,
# the 120000 ms probe cap) with arms ship-300 and sbx. Only the point name differs in its settings, so it
# has its own point_sig and baselines (baseline.sh squeeze ARM). Its rungs lower e15.slice's MemoryMax
# with E15_SQUEEZE_MEMMAX_MB (rung.sh; refused at every other point), and its ladder stops on the
# reclaim rate, not on condition 4 (ladder.sh, experiments/e17-lease/analysis/squeeze_rule.py).
# squeeze-256 (ruling E17B-R21): the same at 256 MiB guests (rung.sh requires E17B_GUEST_RAM_MB=256 there, and 1024
# at squeeze) with D scaled to keep the dataset-to-RAM ratio: 768 x 256/1024 = 192 (template-pycache-d192, built by
# experiments/e17-lease/rig/bringup.sh under E17B=1). e15_is_squeeze POINT is true for both.
#
# The 256 MiB points under E17c (E17C=1; experiments/e17-lease/SPEC.md §13.5, R45; PLAN-E17C Task 10): pycache-d64 and
# squeeze-256 replay experiments/e17-lease/workload/library-256.json (py_analyze at gate-256's ANALYZE_WORK_SCALE) and
# their own corpus pycache-256 (experiments/e17-lease/rig/gen_corpora.sh --gate-256: pycache's, with that py_analyze
# duration). Library and corpus are in the settings, so their point_sig is not E17b's and their baselines are their
# own: the 256 MiB rungs are compared only with each other. With E17C unset both resolve exactly as before.
#
# pycache-l2 and squeeze-l2 (E17d: E17D=1 and fresh-metal only, else return 1; experiments/e17-lease/SPEC.md §14.2,
# PLAN-E17D Task 2): pycache's workspace (the D=256 template, the E17 library, the 120000 ms probe cap) replaying its
# own corpus, pycache-l2 (gen_corpora.sh under E17D=1: pycache's sessions and gaps with turns around a loaded frame).
# pycache-l2 runs sbx, ship-300 and ship-300-l2; squeeze-l2 is pycache-l2 under E17b's squeeze (E15_SQUEEZE_MEMMAX_MB,
# the squeeze ladder rule; e15_is_squeeze) at ship-300 and ship-300-l2 only. ship-300-l2 replays library-l2.json, not
# the point's library (lib.sh e17d_arm_library): the point's settings, and so its point_sig, name library.json.
#
# pycache-baked (E20: E20=1 and fresh-metal only, else return 1; experiments/e20-pmem-dax-rootfs/SPEC.md §4.1): pycache
# exactly (its corpus, the E17 library, D=256, the 120000 ms probe cap, its arms) on the template whose venv is a
# symlink to the rootfs's /opt/venv (template-pycache-d256-baked, built by experiments/e20-pmem-dax-rootfs/rig), with
# the baked rootfs fixture (E15_P_FIXTURE=baked). The template is in the settings, so its point_sig is its own.
#
# E24 (E24=1 and fresh-metal; experiments/e24-density-model/SPEC.md §6): default and lowduty run e24-resident, e24-sbx,
# e24-lease and control; their settings, and so their point_sig, are E15's and E16's.
# pin2700 (E24: E24=1 and fresh-metal only, else returns 1; experiments/e24-density-model/SPEC.md §6, revision
# 2026-12-22b): cell A′'s point. The default point's corpus and template, replaying the command library re-measured with
# the clock pinned at 2.7 GHz ($E15_ROOT/src/e24/library/library-pin2700.json, where E24's sync.sh stages it), arms
# e24-resident e24-sbx e24-lease control, no fallback. E15_P_PIN_KHZ=2700000 (set at this point only, unset otherwise):
# rung.sh refuses a rung here unless every cpufreq policy is pinned at it. The library and the pin are in its settings,
# so its point_sig, N = 1 baselines and run directories are its own; default's are not touched.
#
# lowduty-pin2700 and midduty (E26: E26=1 and fresh-metal only, else return 1; experiments/e26-clock-cells/SPEC.md §6.1,
# §6.6): cell C′'s and cell D's points, arms e24-resident e24-sbx e24-lease control, no fallback. lowduty-pin2700 is
# lowduty's corpus and template replaying pin2700's library with pin2700's E15_P_PIN_KHZ=2700000. midduty replays its
# own corpus, $E15_CORPORA/midduty (the default corpus's (3%, 5%] duty band, widened to (2.5%, 6%] below 300 sessions;
# experiments/e26-clock-cells/extract/midduty.sh writes it at bring-up), with the default library and template. Their
# names (and lowduty-pin2700's library and pin) are in their settings, so their point_sig is their own; pin2700's and
# lowduty's are unchanged.
# pin2700-smtoff and anchor (E26: E26=1 and fresh-metal only, else return 1; SPEC §6.3 and the anchor stage of
# experiments/e26-clock-cells/rig/chain.sh): pin2700's and default's settings under their own names, so X1's SMT-off
# N = 1 calibration and the all-core anchor's have their own baselines and run directories (baseline.sh rewrites
# POINT/ARM/N1*): cell A′'s pin2700 and cell A's default calibrations are never touched. pin2700-smtoff is pin2700 with
# its library and pin; anchor is default's corpus, library and template.

E15_MEM512_SCAN_CLASSES=read,shell_read,search,test,interpreter,lint_check
E15_MEM512_SCAN_CMD='cat /workspace/data.bin >/dev/null'

e15_point() {
  E15_P_CORPUS=$1
  E15_P_LIBRARY=$E15_SRC/commands/library.json
  E15_P_TEMPLATE=$E15_TEMPLATE
  E15_P_TEMPLATE_STAMP=template
  E15_P_IMAGE_MB=256
  E15_P_DATASET_MIB=0
  E15_P_DATASET_SEED=1
  E15_P_SCAN_CLASSES=""
  E15_P_SCAN_CMD=""
  E15_P_FALLBACK=1
  # Never defaulted: unset here so a pycache call cannot leak it into the next point's (setup.sh
  # calls e15_point for several points in one shell).
  unset E15_P_PROBE_CAP_MS
  # E20 (E20=1): the rootfs fixture of the point's snapshot leaves; never set, and never left over, with E20 unset.
  unset E15_P_FIXTURE
  [ "${E20:-}" != 1 ] || E15_P_FIXTURE=orig
  # E24's pin2700 and E26's lowduty-pin2700 only: never set, and never left over, at any other point.
  unset E15_P_PIN_KHZ
  case "$1" in
  default)
    E15_P_ARMS="sbx resident-inf resident-300 control"
    E15_P_FALLBACK=0
    ;;
  short) E15_P_ARMS="sbx resident-inf" ;;
  # lowduty (E16): the default corpus's sessions with duty cycle in (1%, 2%]
  # (experiments/e16-low-duty/extract/duty_band.py); default library and template; its own baselines, no fallback.
  lowduty)
    E15_P_ARMS="sbx resident-inf control"
    E15_P_FALLBACK=0
    ;;
  long | no-infra | no-chains) E15_P_ARMS="sbx resident-inf resident-300" ;;
  # smoke: the bring-up point, a dense subset of the default corpus, every arm.
  smoke) E15_P_ARMS="sbx resident-inf resident-300 control" ;;
  mem512)
    E15_P_ARMS="sbx resident-inf"
    E15_P_CORPUS=default
    E15_P_TEMPLATE=$E15_ROOT/template-mem512/workspace.img
    E15_P_TEMPLATE_STAMP=template-mem512
    E15_P_IMAGE_MB=1024
    E15_P_DATASET_MIB=512
    E15_P_DATASET_SEED=1
    E15_P_SCAN_CLASSES=$E15_MEM512_SCAN_CLASSES
    E15_P_SCAN_CMD=$E15_MEM512_SCAN_CMD
    E15_P_FALLBACK=0
    ;;
  pycache | pycache-low | pycache-d64 | pycache-d768 | squeeze | squeeze-256 | pycache-baked)
    [ "$E15_HOST_PROFILE" = fresh-metal ] || return 1
    [ "$1" != pycache-baked ] || [ "${E20:-}" = 1 ] || return 1
    E15_P_ARMS="sbx resident-300 lease-30 lease-120"
    if e15_is_squeeze "$1"; then
      [ "${E17B:-}" = 1 ] || return 1
      E15_P_ARMS="ship-300 sbx"
    fi
    E15_P_CORPUS=pycache
    [ "$1" != pycache-low ] || E15_P_CORPUS=pycache-low
    E15_P_LIBRARY=$E15_ROOT/src/e17/workload/library.json
    if [ "${E17C:-}" = 1 ]; then
      case "$1" in pycache-d64 | squeeze-256)
        E15_P_LIBRARY=$E15_ROOT/src/e17/workload/library-256.json
        E15_P_CORPUS=pycache-256
        ;;
      esac
    fi
    case "$1" in
    pycache-d64) E15_P_DATASET_MIB=64 ;;
    pycache-d768 | squeeze) E15_P_DATASET_MIB=768 ;;
    squeeze-256) E15_P_DATASET_MIB=192 ;;
    *) E15_P_DATASET_MIB=256 ;;
    esac
    E15_P_DATASET_SEED=1
    E15_P_TEMPLATE_STAMP=template-pycache-d$E15_P_DATASET_MIB
    if [ "$1" = pycache-baked ]; then
      E15_P_TEMPLATE_STAMP=template-pycache-d$E15_P_DATASET_MIB-baked
      E15_P_FIXTURE=baked
    fi
    E15_P_TEMPLATE=$E15_ROOT/$E15_P_TEMPLATE_STAMP/workspace.img
    E15_P_IMAGE_MB=1536
    E15_P_FALLBACK=0
    E15_P_PROBE_CAP_MS=120000
    ;;
  pycache-l2 | squeeze-l2)
    [ "$E15_HOST_PROFILE" = fresh-metal ] && [ "${E17D:-}" = 1 ] || return 1
    E15_P_ARMS="sbx ship-300"
    [ "$1" != squeeze-l2 ] || E15_P_ARMS="ship-300"
    E15_P_CORPUS=pycache-l2
    E15_P_LIBRARY=$E15_ROOT/src/e17/workload/library.json
    E15_P_DATASET_MIB=256
    E15_P_DATASET_SEED=1
    E15_P_TEMPLATE_STAMP=template-pycache-d$E15_P_DATASET_MIB
    E15_P_TEMPLATE=$E15_ROOT/$E15_P_TEMPLATE_STAMP/workspace.img
    E15_P_IMAGE_MB=1536
    E15_P_FALLBACK=0
    E15_P_PROBE_CAP_MS=120000
    # E17d's corpus runs three classes; the rest of the library is not this point's, and a probe of
    # one plans calls the corpus never has (E17D-D2).
    E15_P_PROBE_CLASSES="py_requery py_refit py_short"
    ;;
  # E26's lowduty-pin2700 (E26=1 and fresh-metal only, else return 1; experiments/e26-clock-cells/SPEC.md §6.1) is
  # pin2700 on lowduty's corpus: one case, so the two points share one library and one pin. E26=1 implies E24=1, so
  # its guard is E26's alone.
  pin2700 | lowduty-pin2700 | pin2700-smtoff)
    if [ "$1" = pin2700 ]; then
      [ "$E15_HOST_PROFILE" = fresh-metal ] && [ "${E24:-}" = 1 ] || return 1
      E15_P_CORPUS=default
    elif [ "$1" = pin2700-smtoff ]; then
      [ "$E15_HOST_PROFILE" = fresh-metal ] && [ "${E26:-}" = 1 ] || return 1
      E15_P_CORPUS=default
    else
      [ "$E15_HOST_PROFILE" = fresh-metal ] && [ "${E26:-}" = 1 ] || return 1
      E15_P_CORPUS=lowduty
    fi
    E15_P_ARMS="e24-resident e24-sbx e24-lease control"
    E15_P_LIBRARY=$E15_ROOT/src/e24/library/library-pin2700.json
    E15_P_FALLBACK=0
    E15_P_PIN_KHZ=2700000
    ;;
  # E26's midduty (E26=1 and fresh-metal only, else return 1; SPEC §6.6): its own corpus, $E15_CORPORA/midduty
  # (experiments/e26-clock-cells/extract/midduty.sh), the default library and template.
  midduty)
    [ "$E15_HOST_PROFILE" = fresh-metal ] && [ "${E26:-}" = 1 ] || return 1
    E15_P_ARMS="e24-resident e24-sbx e24-lease control"
    E15_P_FALLBACK=0
    ;;
  # E26's anchor (E26=1 and fresh-metal only, else return 1): default's corpus, library and template, its own name.
  anchor)
    [ "$E15_HOST_PROFILE" = fresh-metal ] && [ "${E26:-}" = 1 ] || return 1
    E15_P_CORPUS=default
    E15_P_ARMS="e24-resident e24-sbx e24-lease control"
    E15_P_FALLBACK=0
    ;;
  *) return 1 ;;
  esac
  # E17b (E17B=1, fresh-metal): the shipped-lease arms run the points sbx runs for criteria 1 and 2 (default, smoke, pycache*).
  if [ "$E15_HOST_PROFILE" = fresh-metal ] && [ "${E17B:-}" = 1 ]; then
    case "$1" in default | smoke | pycache | pycache-low | pycache-d64 | pycache-d768 | pycache-baked) E15_P_ARMS+=" ship-30 ship-120 ship-300" ;; esac
  fi
  # E17c (E17C=1, fresh-metal): ship-300-nd (ship-300 without the idle page-cache drop) runs the same points; the
  # squeeze points keep ship-300 and sbx. The arm list is not in E15_P_SETTINGS, so point_sig is unchanged.
  if [ "$E15_HOST_PROFILE" = fresh-metal ] && [ "${E17C:-}" = 1 ]; then
    case "$1" in default | smoke | pycache | pycache-low | pycache-d64 | pycache-d768 | pycache-baked) E15_P_ARMS+=" ship-300-nd" ;; esac
  fi
  # E22 (E22=1 on E20's profile, fresh-metal): ship-1800 runs E19's and E22's point (E22's long pauses).
  if [ "$E15_HOST_PROFILE" = fresh-metal ] && [ "${E22:-}" = 1 ] && [ "${E20:-}" = 1 ]; then
    case "$1" in pycache-baked) E15_P_ARMS+=" ship-1800" ;; esac
  fi
  # E24 (E24=1, fresh-metal; experiments/e24-density-model/SPEC.md §5, §6): default and lowduty run E24's three arms and
  # control, and only those (the ship-* arms E24's implied E17B=1 adds above are not E24's). Both points keep their own
  # baselines (E15_P_FALLBACK=0 already). The arm list is not in E15_P_SETTINGS, so point_sig is unchanged.
  if [ "$E15_HOST_PROFILE" = fresh-metal ] && [ "${E24:-}" = 1 ]; then
    case "$1" in default | lowduty) E15_P_ARMS="e24-resident e24-sbx e24-lease control" ;; esac
  fi
  # E26 (E26=1, fresh-metal; experiments/e26-clock-cells/SPEC.md §6.2): part H runs e26-host at the default point, after
  # E24's arms. The arm list is not in E15_P_SETTINGS, so point_sig is unchanged.
  if [ "$E15_HOST_PROFILE" = fresh-metal ] && [ "${E26:-}" = 1 ]; then
    case "$1" in default) E15_P_ARMS+=" e26-host" ;; esac
  fi
  # E17d (E17D=1, fresh-metal): ship-300-l2 runs E17d's two points only (rung.sh refuses an arm its point does not list).
  if [ "$E15_HOST_PROFILE" = fresh-metal ] && [ "${E17D:-}" = 1 ]; then
    case "$1" in pycache-l2 | squeeze-l2) E15_P_ARMS+=" ship-300-l2" ;; esac
  fi
  E15_P_SETTINGS="point=$1 corpus=$E15_P_CORPUS library=${E15_P_LIBRARY#"$E15_ROOT"/} template=${E15_P_TEMPLATE#"$E15_ROOT"/}"
  E15_P_SETTINGS+=" image_mb=$E15_P_IMAGE_MB dataset_mib=$E15_P_DATASET_MIB dataset_seed=$E15_P_DATASET_SEED"
  E15_P_SETTINGS+=" scan_classes=$E15_P_SCAN_CLASSES scan_cmd=$E15_P_SCAN_CMD"
  [ -z "${E15_P_PROBE_CAP_MS:-}" ] || E15_P_SETTINGS+=" probe_cap_ms=$E15_P_PROBE_CAP_MS"
  [ -z "${E15_P_PROBE_CLASSES:-}" ] || E15_P_SETTINGS+=" probe_classes=${E15_P_PROBE_CLASSES// /,}"
  [ -z "${E15_P_PIN_KHZ:-}" ] || E15_P_SETTINGS+=" pin_khz=$E15_P_PIN_KHZ"
}

# e15_is_squeeze POINT: one of the E17b squeeze points (their rungs take E15_SQUEEZE_MEMMAX_MB; their ladder stops
# on the squeeze rule).
e15_is_squeeze() { case "$1" in squeeze | squeeze-256 | squeeze-l2) true ;; *) false ;; esac; }

e15_point_sig() {
  e15_point "$1" || return 1
  printf '%s' "$E15_P_SETTINGS" | python3 -c 'import hashlib,sys; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())'
}

e15_point_arms() {
  e15_point "$1" || return 1
  echo "$E15_P_ARMS"
}

e15_templates() { printf '%s\n' default mem512; }
