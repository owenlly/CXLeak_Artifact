#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN="${SCRIPT_DIR}/cxl_io_test"
COUNTERS_FILE="${COUNTERS_FILE:-${SCRIPT_DIR}/perf_counters}"

BDF="${BDF:-0000:16:00.0}"
LAT_CORE="${LAT_CORE:-0}"
PERF_BIN="${PERF_BIN:-perf}"
PERF_USE_SUDO="${PERF_USE_SUDO:-1}"
PERF_FIELD_SEP="${PERF_FIELD_SEP:-;}"
OUT_DIR_DEFAULT="${SCRIPT_DIR}/results/run_cxl_io_perf_sweep_$(date +%Y%m%d_%H%M%S)"
OUT_DIR=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    -o|--out-dir)
      if [[ $# -lt 2 ]]; then
        echo "[ERROR] Missing value for $1" >&2
        exit 1
      fi
      OUT_DIR="$2"
      shift 2
      ;;
    --help|-h)
      cat <<EOF
Usage: $0 [-o OUT_DIR|--out-dir OUT_DIR] [OUT_DIR]

Environment variables:
  BDF             default: ${BDF}
  LAT_CORE        default: ${LAT_CORE}
  COUNTERS_FILE   default: ${COUNTERS_FILE}
  PERF_BIN        default: ${PERF_BIN}
  PERF_USE_SUDO   default: ${PERF_USE_SUDO}
EOF
      exit 0
      ;;
    --*)
      echo "[ERROR] Unknown option: $1" >&2
      exit 1
      ;;
    *)
      if [[ -n "${OUT_DIR}" ]]; then
        echo "[ERROR] Multiple output directories provided." >&2
        exit 1
      fi
      OUT_DIR="$1"
      shift
      ;;
  esac
done

OUT_DIR="${OUT_DIR:-${OUT_DIR_DEFAULT}}"

mkdir "${OUT_DIR}"
mkdir "${OUT_DIR}/logs"

if [[ ! -x "${BIN}" ]]; then
  echo "[INFO] Building benchmark binary..."
  make -C "${SCRIPT_DIR}"
fi

if [[ ! -f "${COUNTERS_FILE}" ]]; then
  echo "[ERROR] Missing perf counters file: ${COUNTERS_FILE}" >&2
  exit 1
fi

declare -a COUNTERS=()
while IFS= read -r raw_line || [[ -n "${raw_line}" ]]; do
  line="${raw_line%%#*}"
  line="$(xargs <<< "${line}")"
  [[ -z "${line}" ]] && continue
  COUNTERS+=("${line}")
done < "${COUNTERS_FILE}"

if [[ "${#COUNTERS[@]}" -eq 0 ]]; then
  echo "[ERROR] No valid perf events found in ${COUNTERS_FILE}" >&2
  exit 1
fi

declare -a CASE_NAMES=()
declare -a CASE_ARGS=()

for duration in 0 5 10 15 20; do
  CASE_NAMES+=("bar_lat_${duration}s")
  CASE_ARGS+=("--bar-latency 0 0x0 4 --lat-core ${LAT_CORE} --lat-duration ${duration}")
done

summary_csv="${OUT_DIR}/summary.csv"
summary_md="${OUT_DIR}/summary.md"
run_log="${OUT_DIR}/run.log"
counters_copy="${OUT_DIR}/perf_counters_used.log"
commands_txt="${OUT_DIR}/commands.txt"

cp "${COUNTERS_FILE}" "${counters_copy}"

echo "case_name,mode,lat_duration_s,counter,scope,returncode,count,unit,event,bench_log,perf_log,command" > "${summary_csv}"
: > "${commands_txt}"

{
  echo "[INFO] Output directory: ${OUT_DIR}"
  echo "[INFO] Binary: ${BIN}"
  echo "[INFO] BDF: ${BDF}"
  echo "[INFO] Lat core: ${LAT_CORE}"
  echo "[INFO] Counters file: ${COUNTERS_FILE}"
  echo "[INFO] Perf binary: ${PERF_BIN} (sudo=${PERF_USE_SUDO})"
  echo "[INFO] Cases:"
  for idx in "${!CASE_NAMES[@]}"; do
    echo "  ${CASE_NAMES[$idx]} :: ${CASE_ARGS[$idx]}"
  done
  echo "[INFO] Counters:"
  while IFS= read -r line; do
    echo "  ${line}"
  done < "${counters_copy}"
  echo
} | tee -a "${run_log}"

parse_perf_line() {
  local perf_log="$1"
  local counter="$2"
  awk -F"${PERF_FIELD_SEP}" -v ev="${counter}" '
    $3 == ev {
      print $1 "|" $2 "|" $3
      exit
    }
  ' "${perf_log}"
}

csv_escape() {
  local value="$1"
  value="${value//\"/\"\"}"
  printf '"%s"' "${value}"
}

for idx in "${!CASE_NAMES[@]}"; do
  case_name="${CASE_NAMES[$idx]}"
  case_args="${CASE_ARGS[$idx]}"
  bench_cmd="${BIN} --bdf ${BDF} ${case_args}"
  mode="cfg"
  lat_duration_s="$(sed -E 's/.*--lat-duration ([0-9]+).*/\1/' <<< "${case_args}")"
  if [[ "${case_name}" == bar_* ]]; then
    mode="bar"
  fi

  for counter in "${COUNTERS[@]}"; do
    scope_args=()
    scope_desc="-a"
    if [[ "${counter}" != unc_* ]]; then
      scope_args=(-C "${LAT_CORE}")
      scope_desc="-C ${LAT_CORE}"
    else
      scope_args=(-a)
    fi

    perf_cmd=()
    if [[ "${PERF_USE_SUDO}" == "1" ]]; then
      perf_cmd+=(sudo)
    fi
    perf_cmd+=("${PERF_BIN}" stat -x "${PERF_FIELD_SEP}" -e "${counter}" "${scope_args[@]}" --)

    run_id="${case_name}__${counter//[^A-Za-z0-9_.-]/_}"
    bench_log="${OUT_DIR}/logs/${run_id}.stdout.log"
    perf_log="${OUT_DIR}/logs/${run_id}.stderr.log"
    full_cmd=("${perf_cmd[@]}" "${BIN}" --bdf "${BDF}")
    read -r -a case_args_array <<< "${case_args}"
    full_cmd+=("${case_args_array[@]}")

    printf '%q ' "${full_cmd[@]}" >> "${commands_txt}"
    printf '\n' >> "${commands_txt}"

    echo "[RUN] ${case_name} :: ${counter}" | tee -a "${run_log}"
    if "${perf_cmd[@]}" "${BIN}" --bdf "${BDF}" "${case_args_array[@]}" > "${bench_log}" 2> "${perf_log}"; then
      rc=0
    else
      rc=$?
      echo "[FAIL] ${case_name} :: ${counter} (rc=${rc})" | tee -a "${run_log}" >&2
      exit "${rc}"
    fi

    parsed_line="$(parse_perf_line "${perf_log}" "${counter}" || true)"
    count=""
    unit=""
    event=""
    if [[ -n "${parsed_line}" ]]; then
      IFS='|' read -r count unit event <<< "${parsed_line}"
    fi

    if [[ ! "${count}" =~ ^[0-9]+([.][0-9]+)?$ ]]; then
      echo "[ERROR] Missing or invalid perf count: ${count}" >&2
      exit 1
    fi

    echo "[${rc}] ${case_name} :: ${counter} :: count=${count:-N/A}" | tee -a "${run_log}"

    printf '%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' \
      "${case_name}" \
      "${mode}" \
      "${lat_duration_s}" \
      "${counter}" \
      "${scope_desc}" \
      "${rc}" \
      "$(csv_escape "${count}")" \
      "$(csv_escape "${unit}")" \
      "$(csv_escape "${event}")" \
      "$(csv_escape "${bench_log}")" \
      "$(csv_escape "${perf_log}")" \
      "$(csv_escape "$(printf '%q ' "${full_cmd[@]}")")" >> "${summary_csv}"
  done
  echo | tee -a "${run_log}"
done

{
  echo "### CXL IO perf Sweep"
  echo
  echo "- BDF: \`${BDF}\`"
  echo "- lat_core: \`${LAT_CORE}\`"
  echo "- counters file: \`${COUNTERS_FILE}\`"
  echo
  while IFS=, read -r case_name mode lat_duration_s counter scope returncode count unit event bench_log perf_log command; do
    [[ "${case_name}" == "case_name" ]] && continue
    echo "- ${case_name} | ${counter} | rc=${returncode} | count=${count}"
  done < "${summary_csv}"
} > "${summary_md}"

echo "[DONE] All runs finished."
echo "[DONE] Summary CSV: ${summary_csv}"
echo "[DONE] Summary Markdown: ${summary_md}"
echo "[DONE] Commands: ${commands_txt}"
