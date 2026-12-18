param([string]$StackName = 'rajai-mode')
. "$PSScriptRoot/server-common.ps1"

$instanceId = Get-RajaiOutput (Get-RajaiStack $StackName) 'InstanceId'
Invoke-RajaiAws @('ec2', 'start-instances', '--instance-ids', $instanceId, '--output', 'json') | Out-Null
Invoke-RajaiAws @('ec2', 'wait', 'instance-running', '--instance-ids', $instanceId) | Out-Null
Write-Host "$instanceId is running."
