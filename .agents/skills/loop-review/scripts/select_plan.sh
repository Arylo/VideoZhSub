#!/usr/bin/env bash
# Independent Bash 3.2+ implementation of ../SKILL.md section "1.5 计划选择脚本".
# It never writes the repository, temporary files, or the Git index.

set -o pipefail
export GIT_NO_LAZY_FETCH=1
export GIT_OPTIONAL_LOCKS=0
export GIT_TERMINAL_PROMPT=0
export LC_ALL=C

PROG=select_plan.sh

usage() {
    cat <<'EOF'
用法：select_plan.sh [TARGET]

  TARGET 省略时，选择唯一一个相对 HEAD 有未提交改动的 ticket 当前计划。
  TARGET 可以是 ticket 编号，或允许的 ticket/milestone 计划路径（不要求未提交）。
  支持 -h / --help（任意位置）；其他选项和多余参数均报错。

退出码：0 已选择（stdout 一行路径）；1 没有候选或出错；2 有多个默认候选。
EOF
}

die() {
    printf '%s：%s\n' "$PROG" "$*" >&2
    exit 1
}

find_root() {
    root=$(git rev-parse --show-toplevel 2>/dev/null) || die "不在 Git 工作区中"
    [[ -n $root ]] || die "无法取得 Git 工作区根目录"
}

exists_entry() {
    [[ -e $1 || -L $1 ]]
}

# Read one TICKET.md and print its current plan path, or nothing for 无.
plan_from_ticket_file() {
    local ticket_file=$1 ticket_name=$2 text head line value count rel num abs
    if ! text=$(cat -- "$ticket_file" 2>/dev/null); then
        die "无法读取工单 $ticket_name"
    fi
    if [[ $text == '## '* ]]; then
        head=
    elif [[ $text == *$'\n## '* ]]; then
        head=${text%%$'\n## '*}
    else
        head=$text
    fi
    value=
    count=0
    while IFS= read -r line || [[ -n $line ]]; do
        line=${line%$'\r'}
        if [[ $line == "- 当前计划："* ]]; then
            count=$((count + 1))
            value=${line#"- 当前计划："}
        fi
    done <<< "$head"
    if [[ $count -ne 1 ]]; then
        die "元数据「当前计划」必须恰好出现一次"
    fi
    value=$(printf '%s' "$value" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')
    if [[ $value == "无" ]]; then
        return 0
    fi
    if [[ $value =~ ^\[PLAN-([1-9][0-9]*)\]\(plan/PLAN-([1-9][0-9]*)\.md\)$ ]]; then
        if [[ ${BASH_REMATCH[1]} != "${BASH_REMATCH[2]}" ]]; then
            die "工单 $ticket_name 的「当前计划」格式无效：$value"
        fi
        num=${BASH_REMATCH[1]}
    else
        die "工单 $ticket_name 的「当前计划」格式无效：$value"
    fi
    rel="docs/tickets/$ticket_name/plan/PLAN-$num.md"
    abs="$root/$rel"
    if ! exists_entry "$abs"; then
        die "计划文件不存在：$rel"
    fi
    if [[ -d $abs ]]; then
        die "计划路径是目录：$rel"
    fi
    printf '%s' "$rel"
}

current_plan_from_ticket() {
    local name=$1 tf abs
    tf="$root/docs/tickets/$name/TICKET.md"
    if ! exists_entry "$tf"; then
        die "工单不存在：$name"
    fi
    plan_from_ticket_file "$tf" "$name"
}

file_has_x() {
    local bits owner group other
    bits=$(LC_ALL=C ls -ld -- "$1" 2>/dev/null) || return 1
    bits=${bits:0:10}
    owner=${bits:1:3}
    group=${bits:4:3}
    other=${bits:7:3}
    [[ $owner == *[xs]* || $group == *[xs]* || $other == *[xs]* ]]
}

config_keys=
config_loaded=0

# Print the complete `filter` attribute value for one path (may be empty).
get_filter_info() {
    local rel=$1 raw pth attr info
    if ! raw=$(git -C "$root" check-attr -z filter -- "$rel" 2>/dev/null | tr '\0' '\n'; printf 'x'); then
        die "无法读取文件属性：$rel"
    fi
    raw=${raw%x}
    {
        IFS= read -r pth
        IFS= read -r attr
        IFS= read -r info
    } <<< "$raw"
    if [[ $pth != "$rel" || $attr != "filter" ]]; then
        die "无法解析 check-attr 输出：$rel"
    fi
    printf '%s' "$info"
}

# Return 0 when any effective filter.<info>.clean/process entry exists.
check_filter_driver() {
    local info=$1
    if [[ $config_loaded -eq 0 ]]; then
        if ! config_keys=$(git -C "$root" config --null --list --name-only 2>/dev/null | tr '\0' '\n'); then
            die "无法读取 Git 配置"
        fi
        config_loaded=1
    fi
    if printf '%s\n' "$config_keys" | grep -Fxq -- "filter.$info.clean"; then
        return 0
    fi
    if printf '%s\n' "$config_keys" | grep -Fxq -- "filter.$info.process"; then
        return 0
    fi
    return 1
}

# Return 0 when the working-tree state differs from HEAD, 1 when equal.
is_candidate() {
    local rel=$1 out mode typ oid rest state abs hx h info digest link target
    if ! out=$(git -C "$root" ls-tree HEAD -- "$rel" 2>/dev/null); then
        die "无法读取 HEAD 树条目：$rel"
    fi
    if [[ -z $out ]]; then
        return 0
    fi
    IFS=$' \t' read -r mode typ oid rest <<< "$out"
    abs="$root/$rel"
    if [[ -L $abs ]]; then
        state=L
    elif [[ -f $abs ]]; then
        state=F
    elif [[ -e $abs ]]; then
        state=O
    else
        state=M
    fi
    if [[ $typ == blob && ( $mode == 100644 || $mode == 100755 ) ]]; then
        info=$(get_filter_info "$rel") || exit 1
        if check_filter_driver "$info"; then
            die "外部 clean/process filter 已配置，拒绝哈希比较：$rel"
        fi
        [[ $state == F ]] || return 0
        hx=0
        [[ $mode == 100755 ]] && hx=1
        if [[ $hx -eq 1 ]]; then
            file_has_x "$abs" || return 0
        else
            if file_has_x "$abs"; then
                return 0
            fi
        fi
        if ! digest=$(git -C "$root" hash-object --path="$rel" -- "$rel" 2>/dev/null); then
            die "无法计算工作区 blob：$rel"
        fi
        if [[ $digest == "$oid" ]]; then
            return 1
        fi
        return 0
    elif [[ $typ == blob && $mode == 120000 ]]; then
        [[ $state == L ]] || return 0
        if ! target=$(git -C "$root" cat-file blob "$oid" 2>/dev/null && printf x); then
            die "无法读取 HEAD 符号链接目标：$rel"
        fi
        target=${target%x}
        if ! link=$(readlink "$abs" 2>/dev/null && printf x); then
            die "无法读取符号链接：$rel"
        fi
        link=${link%x}
        link=${link%$'\n'}
        if [[ $target == "$link" ]]; then
            return 1
        fi
        return 0
    fi
    return 0
}

main() {
    local arg target name tf rel p
    local -a ticket_files=()
    local -a cands=()

    for arg in "$@"; do
        if [[ $arg == "-h" || $arg == "--help" ]]; then
            usage
            exit 0
        fi
    done

    if [[ $# -gt 1 ]]; then
        die "多余参数；最多只接受一个 TARGET"
    fi
    if [[ $# -eq 1 ]]; then
        target=$1
        if [[ -z $target || $target == -* ]]; then
            die "未知选项或空参数：$target"
        fi
        target=${target//\\//}
    fi

    find_root

    if [[ $# -eq 1 ]]; then
        if [[ $target == */* ]]; then
            if [[ $target =~ ^docs/tickets/[A-Za-z0-9][A-Za-z0-9._-]*/plan/PLAN-[1-9][0-9]*\.md$ ]] || \
               [[ $target =~ ^docs/milestones/[A-Za-z0-9][A-Za-z0-9._-]*/plan/PLAN-[1-9][0-9]*\.md$ ]]; then
                :
            else
                die "计划路径无效或越界：$target"
            fi
            p="$root/$target"
            if ! exists_entry "$p"; then
                die "计划文件不存在：$target"
            fi
            if [[ -d $p ]]; then
                die "计划路径是目录：$target"
            fi
            printf '%s\n' "$target"
            exit 0
        fi
        if [[ ! $target =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then
            die "ticket 编号无效：$target"
        fi
        rel=$(current_plan_from_ticket "$target") || exit 1
        if [[ -z $rel ]]; then
            die "工单 $target 当前没有计划"
        fi
        printf '%s\n' "$rel"
        exit 0
    fi

    shopt -s nullglob
    ticket_files=("$root"/docs/tickets/*/TICKET.md)
    for tf in "${ticket_files[@]}"; do
        name=${tf%/TICKET.md}
        name=${name##*/}
        rel=$(plan_from_ticket_file "$tf" "$name") || exit 1
        if [[ -z $rel ]]; then
            continue
        fi
        if is_candidate "$rel"; then
            cands[${#cands[@]}]=$rel
        fi
    done

    if [[ ${#cands[@]} -eq 1 ]]; then
        printf '%s\n' "${cands[0]}"
        exit 0
    fi
    if [[ ${#cands[@]} -eq 0 ]]; then
        die "没有未提交的 ticket 当前计划"
    fi
    {
        printf '发现多个未提交的 ticket 当前计划：\n'
        for rel in "${cands[@]}"; do
            printf '  %s\n' "$rel"
        done
        printf '请使用 /loop-review plan <ticket> 指定。\n'
    } >&2
    exit 2
}

main "$@"
