param([string]$StackName = 'rajai-mode')
. "$PSScriptRoot/server-common.ps1"

$instanceId = Get-RajaiOutput (Get-RajaiStack $StackName) 'InstanceId'
Invoke-RajaiAws @('ec2', 'stop-instances', '--instance-ids', $instanceId, '--output', 'json') | Out-Null
Invoke-RajaiAws @('ec2', 'wait', 'instance-stopped', '--instance-ids', $instanceId) | Out-Null
Write-Host "$instanceId is stopped."
