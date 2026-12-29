#requires -Version 5.1
# Independent PowerShell implementation of ../SKILL.md section "1.5 计划选择脚本".
# Windows PowerShell 5.1 and PowerShell 7+; never writes the repository or the Git index.

$ErrorActionPreference = 'Continue'
$env:GIT_NO_LAZY_FETCH = '1'
$env:GIT_OPTIONAL_LOCKS = '0'
$env:GIT_TERMINAL_PROMPT = '0'

$script:Usage = @'
用法：select_plan.ps1 [TARGET]

  TARGET 省略时，选择唯一一个相对 HEAD 有未提交改动的 ticket 当前计划。
  TARGET 可以是 ticket 编号，或允许的 ticket/milestone 计划路径（不要求未提交）。
  支持 -h / --help（任意位置）；其他选项和多余参数均报错。

退出码：0 已选择（stdout 一行路径）；1 没有候选或出错；2 有多个默认候选。
'@

$script:PlanPrefix = '- 当前计划：'
$script:Root = ''

function Write-Err([string]$Message) {
    [Console]::Error.WriteLine("select_plan.ps1：$Message")
}

function Fail([string]$Message) {
    Write-Err $Message
    exit 1
}

function Git-Text([string[]]$GitArgs) {
    $out = & git -C $script:Root @GitArgs 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw "git $($GitArgs[0]) 失败"
    }
    $pieces = @()
    if ($null -ne $out) {
        foreach ($line in @($out)) { $pieces += [string]$line }
    }
    return [string]::Join("`n", $pieces)
}

function Get-AbsPath([string]$Rel) {
    return [System.IO.Path]::Combine($script:Root, $Rel.Replace('/', [System.IO.Path]::DirectorySeparatorChar))
}

function Get-ItemOrNull([string]$FullPath) {
    return Get-Item -LiteralPath $FullPath -Force -ErrorAction SilentlyContinue
}

function Read-Utf8([string]$FullPath) {
    try {
        return [System.IO.File]::ReadAllText($FullPath, [System.Text.Encoding]::UTF8)
    } catch {
        throw "无法读取 $FullPath：$($_.Exception.Message)"
    }
}

function Require-ExistingNonDir([string]$Rel) {
    $full = Get-AbsPath $Rel
    $item = Get-ItemOrNull $full
    if ($null -eq $item) { Fail "计划文件不存在：$Rel" }
    if ($item.PSIsContainer) { Fail "计划路径是目录：$Rel" }
}

function Get-CurrentPlanValue([string]$Text) {
    if ($Text.StartsWith('## ')) {
        $head = ''
    } else {
        $cut = $Text.IndexOf("`n## ")
        if ($cut -ge 0) { $head = $Text.Substring(0, $cut) } else { $head = $Text }
    }
    $values = @()
    foreach ($rawLine in ($head -split "`n")) {
        $line = $rawLine
        if ($line.EndsWith("`r")) { $line = $line.Substring(0, $line.Length - 1) }
        if ($line.StartsWith($script:PlanPrefix)) {
            $values += $line.Substring($script:PlanPrefix.Length).Trim()
        }
    }
    if ($values.Count -ne 1) { Fail "元数据「当前计划」必须恰好出现一次" }
    return [string]$values[0]
}

function Plan-From-TicketFile([string]$TicketFile, [string]$TicketName) {
    try {
        $text = Read-Utf8 $TicketFile
    } catch {
        throw "无法读取工单 ${TicketName}：$($_.Exception.Message)"
    }
    $value = Get-CurrentPlanValue $text
    if ($value -eq '无') { return $null }
    $match = [regex]::Match($value, '^\[PLAN-([1-9][0-9]*)\]\(plan/PLAN-([1-9][0-9]*)\.md\)$')
    if (-not $match.Success -or $match.Groups[1].Value -ne $match.Groups[2].Value) {
        Fail "工单 $TicketName 的「当前计划」格式无效：$value"
    }
    $rel = "docs/tickets/$TicketName/plan/PLAN-$($match.Groups[1].Value).md"
    Require-ExistingNonDir $rel
    return $rel
}

function Get-CurrentPlanFromTicket([string]$TicketName) {
    $tf = Get-AbsPath "docs/tickets/$TicketName/TICKET.md"
    if ($null -eq (Get-ItemOrNull $tf)) { Fail "工单不存在：$TicketName" }
    return Plan-From-TicketFile $tf $TicketName
}

function Resolve-ExplicitTarget([string]$RawTarget) {
    $target = $RawTarget.Replace('\', '/')
    if ($target.Contains('/')) {
        if ($target -cnotmatch '^docs/(tickets|milestones)/[A-Za-z0-9][A-Za-z0-9._-]*/plan/PLAN-[1-9][0-9]*\.md$') {
            Fail "计划路径无效或越界：$RawTarget"
        }
        Require-ExistingNonDir $target
        return $target
    }
    if ($target -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]*$') {
        Fail "ticket 编号无效：$RawTarget"
    }
    $rel = Get-CurrentPlanFromTicket $target
    if ([string]::IsNullOrEmpty([string]$rel)) { Fail "工单 $target 当前没有计划" }
    return $rel
}

function Test-UnixExecutable([string]$FullPath) {
    if (-not ([System.Environment]::OSVersion.Platform -eq [System.PlatformID]::Unix)) {
        return $false
    }
    try {
        $mode = [System.IO.File]::GetUnixFileMode($FullPath)
        return ((([int]$mode) -band 73) -ne 0)
    } catch {
        return $false
    }
}

function Get-WorktreeState([string]$Rel) {
    $full = Get-AbsPath $Rel
    $item = Get-ItemOrNull $full
    if ($null -eq $item) {
        return [pscustomobject]@{ State = 'M'; X = $false }
    }
    $reparse = [bool]($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint)
    if ($reparse) {
        return [pscustomobject]@{ State = 'L'; X = $false }
    }
    if ($item.PSIsContainer) {
        return [pscustomobject]@{ State = 'O'; X = $false }
    }
    return [pscustomobject]@{ State = 'F'; X = (Test-UnixExecutable $full) }
}

function Get-FilterInfo([string]$Rel) {
    $raw = Git-Text @('check-attr', '-z', 'filter', '--', $Rel)
    $parts = $raw.Split([char]0)
    if ($parts.Length -ne 4 -or $parts[3] -ne '' -or $parts[1] -ne 'filter' -or $parts[0] -ne $Rel) {
        Fail "无法解析 check-attr 输出：$Rel"
    }
    return [string]$parts[2]
}

function Test-FilterDriver([string]$Info) {
    $raw = Git-Text @('config', '--null', '--list', '--name-only')
    $wantedClean = "filter.$Info.clean"
    $wantedProcess = "filter.$Info.process"
    foreach ($key in $raw.Split([char]0)) {
        if ($key -ceq $wantedClean -or $key -ceq $wantedProcess) { return $true }
    }
    return $false
}

function Get-HeadEntry([string]$Rel) {
    $raw = Git-Text @('ls-tree', '-z', 'HEAD', '--', $Rel)
    $records = @($raw.Split([char]0) | Where-Object { $_.Length -gt 0 })
    if ($records.Count -eq 0) { return $null }
    if ($records.Count -ne 1) { throw "无法确定 HEAD 条目：$Rel" }
    $tab = $records[0].IndexOf("`t")
    if ($tab -lt 0) { throw "无法解析 HEAD 条目：$Rel" }
    $fields = $records[0].Substring(0, $tab).Split(' ')
    if ($fields.Count -ne 3) { throw "无法解析 HEAD 条目：$Rel" }
    return [pscustomobject]@{ Mode = $fields[0]; Kind = $fields[1]; Oid = $fields[2] }
}

function Test-PlanDiffersFromHead([string]$Rel) {
    $entry = Get-HeadEntry $Rel
    $wt = Get-WorktreeState $Rel
    if ($null -eq $entry) { return $true }
    if ($entry.Kind -eq 'blob' -and ($entry.Mode -eq '100644' -or $entry.Mode -eq '100755')) {
        $info = Get-FilterInfo $Rel
        if (Test-FilterDriver $info) { Fail "外部 clean/process filter 已配置，拒绝哈希比较：$Rel" }
        if ($wt.State -ne 'F') { return $true }
        $headX = ($entry.Mode -eq '100755')
        if ($headX -ne [bool]$wt.X) { return $true }
        $digest = (Git-Text @('hash-object', "--path=$Rel", '--', $Rel)).Trim()
        return ($digest -ne $entry.Oid)
    }
    if ($entry.Kind -eq 'blob' -and $entry.Mode -eq '120000') {
        if ($wt.State -ne 'L') { return $true }
        $target = Git-Text @('cat-file', 'blob', $entry.Oid)
        $full = Get-AbsPath $Rel
        $item = Get-ItemOrNull $full
        $link = [string]$item.LinkTarget
        if ([string]::IsNullOrEmpty($link)) { Fail "无法读取符号链接目标：$Rel" }
        return ($target -cne $link)
    }
    return $true
}

function Get-DefaultTarget {
    $ticketsDir = [System.IO.Path]::Combine($script:Root, 'docs', 'tickets')
    $dirs = @()
    if (Test-Path -LiteralPath $ticketsDir) {
        $dirs = @(Get-ChildItem -LiteralPath $ticketsDir -Force -Directory -ErrorAction SilentlyContinue | Sort-Object Name)
    }
    $planned = @()
    foreach ($dir in $dirs) {
        $tf = [System.IO.Path]::Combine($dir.FullName, 'TICKET.md')
        if ($null -eq (Get-ItemOrNull $tf)) { continue }
        $rel = Plan-From-TicketFile $tf $dir.Name
        if (-not [string]::IsNullOrEmpty([string]$rel)) { $planned += $rel }
    }
    $candidates = @()
    foreach ($rel in $planned) {
        if (Test-PlanDiffersFromHead $rel) { $candidates += $rel }
    }
    $candidates = @($candidates | Sort-Object)
    if ($candidates.Count -eq 1) { return $candidates[0] }
    if ($candidates.Count -eq 0) { Fail "没有未提交的 ticket 当前计划" }
    Write-Err "发现多个未提交的 ticket 当前计划："
    foreach ($candidate in $candidates) { Write-Err "  $candidate" }
    Write-Err "请使用 /loop-review plan <ticket> 指定。"
    exit 2
}

try {
    $allArgs = @($args)
    foreach ($arg in $allArgs) {
        if ([string]$arg -eq '-h' -or [string]$arg -eq '--help') {
            [Console]::Out.Write($script:Usage)
            exit 0
        }
    }
    if ($allArgs.Count -gt 1) { Fail "多余参数；最多只接受一个 TARGET" }
    $hasTarget = $allArgs.Count -eq 1
    $target = ''
    if ($hasTarget) {
        $target = [string]$allArgs[0]
        if ($target.Length -eq 0 -or $target.StartsWith('-')) { Fail "未知选项或空参数：$target" }
    }

    $rootOut = & git rev-parse --show-toplevel 2>$null
    if ($LASTEXITCODE -ne 0) { Fail "不在 Git 工作区中" }
    $script:Root = ([string]($rootOut | Select-Object -First 1)).TrimEnd()
    if ([string]::IsNullOrEmpty($script:Root)) { Fail "无法取得 Git 工作区根目录" }

    if ($hasTarget) {
        $rel = Resolve-ExplicitTarget $target
    } else {
        $rel = Get-DefaultTarget
    }
    Write-Output $rel
    exit 0
} catch {
    Write-Err $_.Exception.Message
    exit 1
}
