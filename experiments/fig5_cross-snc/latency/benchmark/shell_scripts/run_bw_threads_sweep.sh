#!/usr/bin/env bash
set -euo pipefail

# Sweep bandwidth thread count from 0..31 with:
#   -l 32
#   -n and -N default to 0
# Default modes are read/read and pattern is sequential.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
BIN="${REPO_DIR}/bandwidth-latency"

DURATION_S="${DURATION_S:-20}"
BUF_MB="${BUF_MB:-256}"
LAT_NODE="${LAT_NODE:-0}"
BW_NODE="${BW_NODE:-0}"
LAT_CORE="${LAT_CORE:-32}"
BW_CORE_START="${BW_CORE_START:-1}"
BW_THREAD_START="${BW_THREAD_START:-0}"
BW_THREAD_END="${BW_THREAD_END:-31}"
LAT_RW="${LAT_RW:-read}"
BW_RW="${BW_RW:-read}"
PATTERN="${PATTERN:-seq}"
LAT_PATTERN="${LAT_PATTERN:-${PATTERN}}"
BW_PATTERN="${BW_PATTERN:-${PATTERN}}"
LAT_STRIDE="${LAT_STRIDE:-64}"
BW_STRIDE="${BW_STRIDE:-64}"
LAT_MEM_CHANNEL="${LAT_MEM_CHANNEL:-0}"
BW_MEM_CHANNEL="${BW_MEM_CHANNEL:-0}"
LAT_PERCENTILES="${LAT_PERCENTILES:-0}"
BW_SEQ_UNROLL="${BW_SEQ_UNROLL:-1}"
BW_CHASE_LANES="${BW_CHASE_LANES:-1}"
OUT_DIR="${1:-${REPO_DIR}/results/run_bw_threads_0_31_$(date +%Y%m%d_%H%M%S)}"

if [[ ! "${BW_THREAD_START}" =~ ^[0-9]+$ || ! "${BW_THREAD_END}" =~ ^[0-9]+$ ]] ||
   (( 10#${BW_THREAD_START} > 10#${BW_THREAD_END} || 10#${BW_THREAD_END} > 256 )); then
  echo "[ERROR] Invalid bandwidth thread range" >&2
  exit 1
fi
# Claim a fresh directory so retries cannot overwrite existing measurements.
mkdir -p "$(dirname "${OUT_DIR}")"
mkdir "${OUT_DIR}"
mkdir "${OUT_DIR}/logs"

make -C "${REPO_DIR}"

summary_csv="${OUT_DIR}/summary.csv"
summary_md="${OUT_DIR}/summary.md"
run_log="${OUT_DIR}/run.log"

if [[ "${LAT_PERCENTILES}" == "1" ]]; then
  echo "bw_threads,summary_line,latency_ns,latency_p90_ns,latency_p95_ns,latency_p99_ns,bandwidth_MBps,log_file" > "${summary_csv}"
else
  echo "bw_threads,summary_line,latency_ns,bandwidth_MBps,log_file" > "${summary_csv}"
fi

echo "[INFO] Output directory: ${OUT_DIR}" | tee -a "${run_log}"
echo "[INFO] lat_node=${LAT_NODE}, bw_node=${BW_NODE}, lat_core=${LAT_CORE}, bw_threads=${BW_THREAD_START}-${BW_THREAD_END}, duration=${DURATION_S}s, buf_size=${BUF_MB}MB" | tee -a "${run_log}"
echo "[INFO] lat_pattern=${LAT_PATTERN}, bw_pattern=${BW_PATTERN}, lat_rw=${LAT_RW}, bw_rw=${BW_RW}" | tee -a "${run_log}"
echo "[INFO] bw_seq_unroll=${BW_SEQ_UNROLL}, bw_chase_lanes=${BW_CHASE_LANES}" | tee -a "${run_log}"
echo "[INFO] lat_percentiles=${LAT_PERCENTILES}" | tee -a "${run_log}"
echo "[INFO] lat_stride=${LAT_STRIDE}, bw_stride=${BW_STRIDE}, lat_channel=${LAT_MEM_CHANNEL}, bw_channel=${BW_MEM_CHANNEL}" | tee -a "${run_log}"
echo | tee -a "${run_log}"

lat_percentile_flag=()
if [[ "${LAT_PERCENTILES}" == "1" ]]; then
  lat_percentile_flag=(--lat-percentiles)
fi

bw_mlp_flags=()
if [[ "${BW_SEQ_UNROLL}" != "1" ]]; then
  bw_mlp_flags+=(--bw-seq-unroll "${BW_SEQ_UNROLL}")
fi
if [[ "${BW_CHASE_LANES}" != "1" ]]; then
  bw_mlp_flags+=(--bw-chase-lanes "${BW_CHASE_LANES}")
fi

for bw_threads in $(seq "${BW_THREAD_START}" "${BW_THREAD_END}"); do
  log_file="${OUT_DIR}/logs/bw_${bw_threads}.log"
  echo "[RUN] bw_threads=${bw_threads}" | tee -a "${run_log}"

  if [[ "${bw_threads}" -eq 0 ]]; then
    bw_flag=(-b 0)
  else
    bw_end=$((BW_CORE_START + bw_threads - 1))
    bw_flag=(-B "${BW_CORE_START}-${bw_end}")
  fi

  "${BIN}" \
    "${bw_flag[@]}" \
    -l "${LAT_CORE}" \
    -n "${LAT_NODE}" \
    -N "${BW_NODE}" \
    -s "${LAT_STRIDE}" \
    -S "${BW_STRIDE}" \
    -c "${LAT_MEM_CHANNEL}" \
    -C "${BW_MEM_CHANNEL}" \
    -p "${LAT_PATTERN}" \
    -P "${BW_PATTERN}" \
    -r "${LAT_RW}" \
    -R "${BW_RW}" \
    "${bw_mlp_flags[@]}" \
    "${lat_percentile_flag[@]}" \
    -t "${DURATION_S}" \
    -m "${BUF_MB}" 2>&1 | tee "${log_file}"

  summary_line="$(awk '/^SUMMARY:/{line=$0} END{print line}' "${log_file}")"
  latency_stats_line=""
  latency_p90_ns=""
  latency_p95_ns=""
  latency_p99_ns=""
  summary_pattern='^SUMMARY: bw_threads=([0-9]+), latency=([0-9]+[.][0-9]+) ns, bandwidth=([0-9]+[.][0-9]+) MB/s$'
  if [[ ! "${summary_line}" =~ ${summary_pattern} ]]; then
    echo "[ERROR] Missing or malformed SUMMARY in ${log_file}" | tee -a "${run_log}" >&2
    exit 1
  fi
  if [[ "${BASH_REMATCH[1]}" != "${bw_threads}" ]]; then
    echo "[ERROR] SUMMARY thread count mismatch in ${log_file}" >&2
    exit 1
  fi
  latency_ns="${BASH_REMATCH[2]}"
  bandwidth_MBps="${BASH_REMATCH[3]}"
  if ! awk -v lat="${latency_ns}" -v bw="${bandwidth_MBps}" -v n="${bw_threads}"       'BEGIN {exit !(lat > 0 && ((n == 0 && bw == 0) || (n > 0 && bw > 0)))}'; then
    echo "[ERROR] Invalid measurement in ${log_file}" >&2
    exit 1
  fi

  if [[ "${LAT_PERCENTILES}" == "1" ]]; then
    latency_stats_line="$(awk '/^LATENCY_STATS:/{line=$0} END{print line}' "${log_file}")"
    if [[ -z "${latency_stats_line}" ]]; then
      echo "[ERROR] Missing LATENCY_STATS in ${log_file}" | tee -a "${run_log}" >&2
      exit 1
    else
      latency_p90_ns="$(awk -F'p90=| ns, p95=' '{print $2}' <<< "${latency_stats_line}")"
      latency_p95_ns="$(awk -F'p95=| ns, p99=' '{print $2}' <<< "${latency_stats_line}")"
      latency_p99_ns="$(awk -F'p99=| ns, accesses=' '{print $2}' <<< "${latency_stats_line}")"
      for percentile in "${latency_p90_ns}" "${latency_p95_ns}" "${latency_p99_ns}"; do
        if [[ ! "${percentile}" =~ ^[0-9]+[.][0-9]+$ ]]; then
          echo "[ERROR] Invalid latency percentile in ${log_file}" >&2
          exit 1
        fi
      done
    fi
  fi

  echo "[bw ${bw_threads}] ${summary_line}" | tee -a "${run_log}"
  if [[ "${LAT_PERCENTILES}" == "1" && -n "${latency_stats_line}" ]]; then
    echo "[bw ${bw_threads}] ${latency_stats_line}" | tee -a "${run_log}"
  fi
  # Quote the path field so output directories containing commas remain valid CSV.
  csv_log_file="${log_file//\"/\"\"}"
  if [[ "${LAT_PERCENTILES}" == "1" ]]; then
    printf "%d,\"%s\",%s,%s,%s,%s,%s,\"%s\"\n" \
      "${bw_threads}" \
      "${summary_line}" \
      "${latency_ns}" \
      "${latency_p90_ns}" \
      "${latency_p95_ns}" \
      "${latency_p99_ns}" \
      "${bandwidth_MBps}" \
      "${csv_log_file}" >> "${summary_csv}"
  else
    printf "%d,\"%s\",%s,%s,\"%s\"\n" \
      "${bw_threads}" \
      "${summary_line}" \
      "${latency_ns}" \
      "${bandwidth_MBps}" \
      "${csv_log_file}" >> "${summary_csv}"
  fi
  echo | tee -a "${run_log}"
done

{
  echo "### Bandwidth Thread Sweep"
  echo
  echo "- Parameters: \`-b {${BW_THREAD_START}..${BW_THREAD_END}} -l ${LAT_CORE} -n ${LAT_NODE} -N ${BW_NODE} -s ${LAT_STRIDE} -S ${BW_STRIDE} -c ${LAT_MEM_CHANNEL} -C ${BW_MEM_CHANNEL} -p ${LAT_PATTERN} -P ${BW_PATTERN} -r ${LAT_RW} -R ${BW_RW} ${bw_mlp_flags[*]} ${lat_percentile_flag[*]} -t ${DURATION_S} -m ${BUF_MB}\`"
  echo
  while IFS= read -r row; do
    [[ "${row}" == bw_threads,* ]] && continue
    bw_threads="$(awk -F, '{print $1}' <<< "${row}")"
    summary="$(awk -F'"' '{print $2}' <<< "${row}")"
    echo "- bw_threads ${bw_threads}: ${summary}"
  done < "${summary_csv}"
} > "${summary_md}"

echo "[DONE] All runs finished."
echo "[DONE] Summary CSV: ${summary_csv}"
echo "[DONE] Summary Markdown: ${summary_md}"
