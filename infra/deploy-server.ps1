param([string]$StackName = 'rajai-mode')
. "$PSScriptRoot/server-common.ps1"

function Get-ServerTemplate {
    # The live day-1 role can differ from Git. Keep it intact in the deployment copy.
    $local = Get-Content -LiteralPath "$PSScriptRoot/template.yaml" -Raw
    $live = Invoke-RajaiAws @('cloudformation', 'get-template', '--stack-name', $StackName,
        '--template-stage', 'Original', '--query', 'TemplateBody', '--output', 'text')
    $role = [regex]'(?ms)^  ServerRole:\r?\n.*?(?=^  ServerInstanceProfile:)'
    if (-not $role.IsMatch($live) -or -not $role.IsMatch($local)) {
        throw 'Cannot identify the day-1 ServerRole in both templates.'
    }
    return $local.Replace($role.Match($local).Value, $role.Match($live).Value)
}

function Test-RajaiImageReference {
    param($Change)

    # CloudFormation reports an unversioned SSM reference as conditional even for the same AMI.
    if ($Change.LogicalResourceId -ne 'ServerInstance') { return $false }
    $images = @($Change.Details | Where-Object { $_.Target.Name -eq 'ImageId' })
    # With property values included, an unchanged dynamic ImageId can be omitted.
    if (-not $Change.Details.Count -or $images.Count -gt 1 -or
        ($images.Count -and $images[0].Evaluation -ne 'Dynamic')) { return $false }
    # CloudFormation marks this VPC attachment conditional. Only append the web
    # group to the existing API group and reject any other property change.
    $other = @($Change.Details | Where-Object { $_.Target.Name -ne 'ImageId' })
    if ($other.Count) {
        if ($other | Where-Object { $_.Target.Name -ne 'SecurityGroupIds' -or
            $_.Target.RequiresRecreation -eq 'Always' }) { return $false }
        if ('WebSecurityGroup.GroupId' -notin $other.CausingEntity) { return $false }
        $before = ($Change.BeforeContext | ConvertFrom-Json).Properties.SecurityGroupIds
        $after = ($Change.AfterContext | ConvertFrom-Json).Properties.SecurityGroupIds
        if ($before.Count -ne 1 -or $after.Count -ne 2 -or $before[0] -ne $after[0]) {
            return $false
        }
    }
    $image = Invoke-RajaiAws @('ec2', 'describe-instances', '--instance-ids', $Change.PhysicalResourceId,
        '--query', 'Reservations[0].Instances[0].ImageId', '--output', 'text')
    $ubuntu = Invoke-RajaiAws @('ssm', 'get-parameter', '--name',
        '/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id',
        '--query', 'Parameter.Value', '--output', 'text')
    return ($image -match '^ami-[0-9a-f]+$' -and $image -eq $ubuntu)
}

function Publish-ServerStage {
    param([string]$Template, [System.Collections.IDictionary]$Values)

    $overrides = foreach ($name in $Values.Keys) { "$name=$($Values[$name])" }
    $options = @('cloudformation', 'deploy', '--template-file', $Template,
        '--stack-name', $StackName, '--capabilities', 'CAPABILITY_NAMED_IAM',
        '--no-execute-changeset', '--no-fail-on-empty-changeset', '--parameter-overrides')
    $executing = $false
    try {
        $plan = Invoke-RajaiAws ($options + $overrides)
        if ($plan -match 'No changes to deploy') {
            Write-Host 'No stack changes needed.'
            return
        }
        if ($plan -notmatch 'arn:aws:cloudformation:ap-southeast-2:\d+:changeSet/[\w-]+/[\w-]+') {
            throw "Could not identify the new change set. $plan"
        }
        $changeSet = $Matches[0]
        $changes = Invoke-RajaiAws @('cloudformation', 'describe-change-set',
            '--change-set-name', $changeSet, '--include-property-values',
            '--query', 'Changes[].ResourceChange', '--output', 'json')
        $allowed = @('ServerSecurityGroup', 'WebSecurityGroup', 'ServerInstance', 'ServerAddress',
            'ApiDistribution', 'WebDistribution')
        foreach ($item in ($changes | ConvertFrom-Json)) {
            Write-Host "$($item.Action) $($item.LogicalResourceId)"
            if ($item.LogicalResourceId -notin $allowed -or $item.Action -notin 'Add','Modify' -or
                $item.Replacement -eq 'True' -or
                ($item.Replacement -eq 'Conditional' -and -not (Test-RajaiImageReference $item))) {
                throw "Unexpected resource change. Review $changeSet before continuing."
            }
        }
        $executing = $true
        Invoke-RajaiAws @('cloudformation', 'execute-change-set', '--change-set-name', $changeSet) | Out-Null
        Invoke-RajaiAws @('cloudformation', 'wait', 'stack-update-complete', '--stack-name', $StackName) | Out-Null
    } catch {
        $failure = $_.Exception.Message
        if (-not $executing -or $failure -match 'explicit deny|service control policy') { throw }
        $events = Invoke-RajaiAws @('cloudformation', 'describe-stack-events', '--stack-name', $StackName,
            '--max-items', '20', '--query', "StackEvents[?contains(ResourceStatus, 'FAILED')].[LogicalResourceId,PhysicalResourceId,ResourceStatusReason]",
            '--output', 'json')
        throw "$failure`nFailed stack events: $events"
    }
}

$prefix = Invoke-RajaiAws @('ec2', 'describe-managed-prefix-lists', '--filters',
    'Name=prefix-list-name,Values=com.amazonaws.global.cloudfront.origin-facing',
    '--query', 'PrefixLists[0].PrefixListId', '--output', 'text')
if ($prefix -notmatch '^pl-[0-9a-f]+$') { throw 'CloudFront prefix list missing in Sydney.' }

$stack = Get-RajaiStack $StackName
$values = [ordered]@{ ApiOriginDomain = '' }
foreach ($parameter in $stack.Parameters) {
    $values[$parameter.ParameterKey] = $parameter.ParameterValue
}
if (-not $values.Contains('WebOrigins')) { throw 'Missing existing WebOrigins parameter.' }
$values['DeployServer'] = 'true'
$values['CloudFrontPrefixListId'] = $prefix
if (-not $values['InstanceType']) { $values['InstanceType'] = 'm7i-flex.large' }

$body = Get-ServerTemplate
$template = [IO.Path]::GetTempFileName()
try {
    [IO.File]::WriteAllText($template, $body)
    Write-Host "Stage 1: $($values['InstanceType']) with $prefix. Preserving existing stack parameters."
    Publish-ServerStage $template $values
    $stack = Get-RajaiStack $StackName
    $instanceId = Get-RajaiOutput $stack 'InstanceId'
    $ip = Get-RajaiOutput $stack 'ElasticIp'
    Write-Host "InstanceId=$instanceId"
    Write-Host "ElasticIp=$ip"

    $expected = "ec2-$($ip.Replace('.', '-')).ap-southeast-2.compute.amazonaws.com"
    for ($attempt = 1; $attempt -le 12; $attempt++) {
        $domain = Invoke-RajaiAws @('ec2', 'describe-instances', '--instance-ids', $instanceId,
            '--query', 'Reservations[0].Instances[0].PublicDnsName', '--output', 'text')
        if ($domain -eq $expected) { break }
        if ($attempt -lt 12) { Start-Sleep -Seconds 5 }
    }
    if ($domain -ne $expected) { throw "Expected $expected for $ip but got '$domain'." }

    if ($values['ApiOriginDomain'] -ne $domain) {
        Write-Host "Stage 2: CloudFront origin $domain"
        $values['ApiOriginDomain'] = $domain
        Publish-ServerStage $template $values
        $stack = Get-RajaiStack $StackName
    }
    Write-Host "ApiUrl=$(Get-RajaiOutput $stack 'ApiUrl')"
    Write-Host "WebUrl=$(Get-RajaiOutput $stack 'WebUrl')"
} finally {
    Remove-Item -LiteralPath $template -Force
}
