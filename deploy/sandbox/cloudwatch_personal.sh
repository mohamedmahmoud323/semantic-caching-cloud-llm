#!/usr/bin/env bash
# CloudShell, personal AWS account, after deploy.sh:  bash deploy/sandbox/cloudwatch_personal.sh
# One CloudWatch dashboard (CPU, memory, swap, network, disk, disk I/O) and two alarms for the instance.
# EC2 metrics (AWS/EC2) come from the hypervisor; memory, swap, disk and the OS-level CPU/network
# come from the CloudWatch agent (namespace SemCache), which EC2 does not report by itself.
set -euo pipefail
export AWS_DEFAULT_REGION=${AWS_DEFAULT_REGION:-us-east-1} AWS_PAGER=""
source "$HOME/semcache.env"
R=$AWS_DEFAULT_REGION
W() { # title, metrics-json, stat
  printf '{"type":"metric","width":8,"height":6,"properties":{"title":"%s","region":"%s","period":60,"stat":"%s","view":"timeSeries","metrics":%s}}' "$1" "$R" "$3" "$2"
}
CPU='[["AWS/EC2","CPUUtilization","InstanceId","'$ID'"],["SemCache","cpu_usage_iowait","InstanceId","'$ID'","cpu","cpu-total"]]'
MEM='[["SemCache","mem_used_percent","InstanceId","'$ID'"],["SemCache","swap_used_percent","InstanceId","'$ID'"]]'
NET='[["AWS/EC2","NetworkIn","InstanceId","'$ID'"],["AWS/EC2","NetworkOut","InstanceId","'$ID'"]]'
DSK='[["SemCache","disk_used_percent","InstanceId","'$ID'","path","/","device","nvme0n1p1","fstype","xfs"]]'
DIO='[["AWS/EC2","EBSReadBytes","InstanceId","'$ID'"],["AWS/EC2","EBSWriteBytes","InstanceId","'$ID'"]]'
SC='[["AWS/EC2","StatusCheckFailed","InstanceId","'$ID'"]]'
BODY="{\"widgets\":[$(W 'CPU (%)' "$CPU" Average),$(W 'Memory and swap used (%)' "$MEM" Average),$(W 'Network bytes per minute' "$NET" Sum),$(W 'Root volume used (%)' "$DSK" Average),$(W 'EBS read/write bytes per minute' "$DIO" Sum),$(W 'Status checks failed' "$SC" Maximum)]}"
aws cloudwatch put-dashboard --dashboard-name SemCache --dashboard-body "$BODY" >/dev/null
aws cloudwatch put-metric-alarm --alarm-name semcache-cpu-high --namespace AWS/EC2 --metric-name CPUUtilization \
  --dimensions Name=InstanceId,Value="$ID" --statistic Average --period 300 --evaluation-periods 3 \
  --threshold 95 --comparison-operator GreaterThanThreshold --treat-missing-data notBreaching
aws cloudwatch put-metric-alarm --alarm-name semcache-memory-high --namespace SemCache --metric-name mem_used_percent \
  --dimensions Name=InstanceId,Value="$ID" --statistic Average --period 300 --evaluation-periods 3 \
  --threshold 92 --comparison-operator GreaterThanThreshold --treat-missing-data notBreaching
echo "dashboard SemCache and alarms semcache-cpu-high, semcache-memory-high created in $R"
