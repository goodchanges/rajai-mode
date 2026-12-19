param(
    [Parameter(Position = 0)][string]$WebUrl,
    [string]$StackName = 'rajai-mode'
)
. "$PSScriptRoot/server-common.ps1"

$stack = Get-RajaiStack $StackName
$origin = Get-RajaiOutput $stack 'WebUrl'
if ($origin -cnotmatch '\Ahttps://[a-z0-9]+\.cloudfront\.net\z' -or
    ($WebUrl -and $WebUrl.TrimEnd('/') -ne $origin)) {
    throw 'Use the WebUrl output of this stack.'
}
$origins = "http://localhost:3000,$origin"
$current = $stack.Parameters | Where-Object ParameterKey -eq 'WebOrigins'
if (-not $current) { throw 'Missing existing WebOrigins parameter.' }
if ($stack.StackStatus -like '*_IN_PROGRESS') { throw 'Wait for the current stack operation to finish.' }
if ($current.ParameterValue -ceq $origins) {
    Write-Host 'WebOrigins is already configured.'
    return
}

# Use the deployed template and pass all five non-secret parameters explicitly.
$parameters = foreach ($item in $stack.Parameters) {
    if ($item.ParameterKey -eq 'WebOrigins') {
        @{ ParameterKey = 'WebOrigins'; ParameterValue = $origins }
    } else {
        if ($item.ParameterValue -eq '****') { throw "Cannot forward a masked stack parameter." }
        @{ ParameterKey = $item.ParameterKey; ParameterValue = $item.ParameterValue }
    }
}

$changeSet = 'web-origin-' + [guid]::NewGuid().ToString('N')
$target = @('--stack-name', $StackName, '--change-set-name', $changeSet)
$file = [IO.Path]::GetTempFileName()
try {
    # JSON keeps both origins in one CommaDelimitedList value across PowerShell versions.
    [IO.File]::WriteAllText($file, (ConvertTo-Json -InputObject @($parameters) -Compress))
    Invoke-RajaiAws (@('cloudformation', 'create-change-set', '--change-set-type', 'UPDATE',
        '--use-previous-template', '--capabilities', 'CAPABILITY_NAMED_IAM',
        '--parameters', "file://$file") + $target) | Out-Null
} finally {
    Remove-Item -LiteralPath $file -Force
}

Invoke-RajaiAws (@('cloudformation', 'wait', 'change-set-create-complete') + $target) | Out-Null
$plan = Invoke-RajaiAws (@('cloudformation', 'describe-change-set', '--query',
    'Changes[].ResourceChange', '--output', 'json') + $target)
$bucketChange = $false
foreach ($change in ($plan | ConvertFrom-Json)) {
    if ($change.Action -eq 'Modify' -and $change.LogicalResourceId -eq 'MediaBucket' -and
        $change.Replacement -eq 'False' -and $change.Details.Count -gt 0 -and
        -not ($change.Details | Where-Object { $_.Target.Name -ne 'CorsConfiguration' })) {
        $bucketChange = $true
        continue
    }
    # CloudFormation also lists consumers of the bucket ARN and instance ID.
    # Only allow the existing references, with no resource replacement.
    if ($change.Action -eq 'Modify' -and $change.Replacement -eq 'False' -and
        $change.Details.Count -eq 1 -and $change.Details[0].Evaluation -eq 'Dynamic') {
        $detail = $change.Details[0]
        if ($change.LogicalResourceId -eq 'ServerAddress' -and
            $detail.Target.Name -eq 'InstanceId' -and $detail.ChangeSource -eq 'ResourceReference' -and
            $detail.CausingEntity -eq 'ServerInstance') { continue }
        if ($change.LogicalResourceId -eq 'ServerRole' -and
            $detail.Target.Name -eq 'Policies' -and $detail.ChangeSource -eq 'ResourceAttribute' -and
            $detail.CausingEntity -eq 'MediaBucket.Arn') { continue }
    }
    # As in deploy-server.ps1, a dynamic AMI reference can appear even if unchanged.
    if ($change.Action -eq 'Modify' -and $change.LogicalResourceId -eq 'ServerInstance' -and
        $change.Replacement -eq 'Conditional' -and $change.Details.Count -eq 1 -and
        $change.Details[0].Target.Name -eq 'ImageId' -and $change.Details[0].Evaluation -eq 'Dynamic') {
        $image = Invoke-RajaiAws @('ec2', 'describe-instances', '--instance-ids', $change.PhysicalResourceId,
            '--query', 'Reservations[0].Instances[0].ImageId', '--output', 'text')
        $ubuntu = Invoke-RajaiAws @('ssm', 'get-parameter', '--name',
            '/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id',
            '--query', 'Parameter.Value', '--output', 'text')
        if ($image -match '^ami-[0-9a-f]+$' -and $image -eq $ubuntu) { continue }
    }
    throw "Unexpected change to $($change.LogicalResourceId). Review $changeSet in CloudFormation."
}
if (-not $bucketChange) { throw "No S3 CORS change found. Review $changeSet in CloudFormation." }

Invoke-RajaiAws (@('cloudformation', 'execute-change-set') + $target) | Out-Null
Invoke-RajaiAws @('cloudformation', 'wait', 'stack-update-complete', '--stack-name', $StackName) | Out-Null
$updated = (Get-RajaiStack $StackName).Parameters | Where-Object ParameterKey -eq 'WebOrigins'
if ($updated.ParameterValue -cne $origins) { throw 'Could not verify WebOrigins after the update.' }
Write-Host "WebOrigins=$origins"
