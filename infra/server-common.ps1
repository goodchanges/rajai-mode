# Shared by the Sydney-only server scripts. Let AWS errors reach the caller verbatim.
$ErrorActionPreference = 'Stop'

function Invoke-RajaiAws {
    param([Parameter(Mandatory)][string[]]$Arguments)

    $lines = & aws @Arguments --region ap-southeast-2 --no-cli-pager --color off 2>&1
    $result = ($lines -join "`n").Trim()
    if ($LASTEXITCODE -ne 0) { throw $result }
    return $result
}

function Get-RajaiStack {
    param([string]$StackName)

    $json = Invoke-RajaiAws @('cloudformation', 'describe-stacks', '--stack-name', $StackName,
        '--query', 'Stacks[0]', '--output', 'json')
    return ($json | ConvertFrom-Json)
}

function Get-RajaiOutput {
    param($Stack, [string]$Name)

    $value = ($Stack.Outputs | Where-Object OutputKey -eq $Name).OutputValue
    if (-not $value) { throw "Stack output $Name is missing." }
    return $value
}
