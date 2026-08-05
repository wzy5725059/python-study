#!/usr/bin/env python3
import argparse
import hashlib
import re
import shutil
import tempfile
import zipfile
from collections import defaultdict
from datetime import datetime
from difflib import unified_diff
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

# 日期格式，用于从 zip 文件名中提取前缀日期
DATE_FORMAT = "%Y%m%d"
# 匹配 zip 文件名前 8 位日期，其后可跟任意字符
KEY_PATTERN = re.compile(r"^(?P<date>\d{8}).*")


def parse_config(config_path: Path) -> Dict[str, str]:
    """读取配置文件，返回 key/value 字典。

    Args:
        config_path: 配置文件路径，通常为 YAML 或类似文本文件。

    Returns:
        解析后的配置字典。
    """
    config = {}
    if not config_path.exists():
        raise FileNotFoundError(f"配置文件不存在: {config_path}")

    with config_path.open("r", encoding="utf-8") as stream:
        for raw_line in stream:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            config[key.strip()] = value.strip()
    return config


def parse_date_range(start_date: Optional[str], end_date: Optional[str], default_date: Optional[str]) -> Tuple[datetime, datetime]:
    """解析开始/结束日期，支持只传一个日期或使用默认 tradeDate。

    Args:
        start_date: 命令行传入的起始日期，格式 YYYYMMDD。
        end_date: 命令行传入的结束日期，格式 YYYYMMDD。
        default_date: 配置文件中的默认 tradeDate，当未传入日期时使用。

    Returns:
        解析后起始和结束日期的 datetime 对象。
    """
    if not start_date and not end_date:
        if not default_date:
            raise ValueError("必须提供 start-date 或配置文件中的 tradeDate")
        start_date = end_date = default_date

    if start_date and not end_date:
        end_date = start_date
    if end_date and not start_date:
        start_date = end_date

    start = datetime.strptime(start_date, DATE_FORMAT)
    end = datetime.strptime(end_date, DATE_FORMAT)
    if start > end:
        raise ValueError("开始日期不能晚于结束日期")
    return start, end


def parse_zip_name(filename: str) -> Tuple[Optional[str], Optional[str]]:
    """从 zip 文件名中提取日期前缀并返回统一 key。

    Args:
        filename: zip 文件名，例如 20220119dfdfdsfsdfsdfsdfsd011.zip。

    Returns:
        元组 (date, key)，date 为日期字符串，key 作为分组索引用于比较。
    """
    match = KEY_PATTERN.match(filename)
    if not match:
        return None, None
    return match.group("date"), match.group("date")


# 正则用于从文件名中剥离前置日期部分，例如 20220119_保证金参数表.txt -> 保证金参数表
INNER_NAME_PATTERN = re.compile(r"^(?:\d{8}_)?(?P<name>.+)$")


def normalize_inner_name(filename: str) -> str:
    """标准化压缩包内部文件名，去掉可能的日期前缀。

    Args:
        filename: 压缩包内的单个文件名，例如 20220119_保证金参数表.txt。

    Returns:
        去掉日期前缀后的文件基本名称，例如 保证金参数表。
    """
    stem = Path(filename).stem
    match = INNER_NAME_PATTERN.match(stem)
    if not match:
        return stem
    return match.group("name")


def is_date_in_range(date_text: str, start: datetime, end: datetime) -> bool:
    """检查日期字符串是否落在指定的日期范围内。

    Args:
        date_text: 从 zip 文件名中提取的日期字符串。
        start: 范围起始日期。
        end: 范围结束日期。

    Returns:
        如果日期在范围内则返回 True，否则返回 False。
    """
    try:
        point = datetime.strptime(date_text, DATE_FORMAT)
    except ValueError:
        return False
    return start <= point <= end


def compute_md5(path: Path) -> str:
    """计算文件的 MD5 值用于快速一致性检查。

    Args:
        path: 目标文件路径。

    Returns:
        文件内容的 MD5 十六进制字符串。
    """
    digest = hashlib.md5()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8192), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_extract(zip_path: Path, dest_dir: Path, charset: str) -> None:
    """安全地解压 zip 文件到目标目录，防止路径穿越攻击。

    Args:
        zip_path: 要解压的 zip 文件路径。
        dest_dir: 解压目标目录。
    """
    with zipfile.ZipFile(zip_path, "r",metadata_encoding=charset) as archive:
        for member in archive.infolist():
            target_path = (dest_dir / member.filename).resolve()
            if not str(target_path).startswith(str(dest_dir.resolve())):
                raise ValueError(f"Zip 包含非法路径: {member.filename}")
        archive.extractall(dest_dir)


def collect_zip_files(directory: Path, start: datetime, end: datetime) -> List[Path]:
    """收集目录下符合日期范围的 zip 文件。

    Args:
        directory: 搜索 zip 文件的目录。
        start: 允许的起始日期。
        end: 允许的结束日期。

    Returns:
        符合日期范围的 zip 文件路径列表。
    """
    if not directory.exists() or not directory.is_dir():
        return []
    return [path for path in directory.iterdir() if path.is_file() and parse_zip_name(path.name)[0] and is_date_in_range(parse_zip_name(path.name)[0], start, end)]


def build_zip_index(files: List[Path]) -> Dict[str, List[Path]]:
    """按日期前缀建立 zip 文件索引以便 source/target 配对比较。

    Args:
        files: 需要索引的 zip 文件列表。

    Returns:
        以日期前缀为 key 的 zip 文件列表字典。
    """
    index = defaultdict(list)
    for file_path in files:
        date_text, key = parse_zip_name(file_path.name)
        if not date_text or not key:
            continue
        index[key].append(file_path)
    return index


def sanitize_filename(name: str) -> str:
    """将字符串转换为文件名安全格式，替换非法字符。"""
    stem = Path(name).stem
    # 完整匹配：8位日期 + 32位 UUID (hex 无短横) + 末尾 id(3位数字 或 3位数字 + 'S' + 若干数字)
    m = re.match(r"^(?P<date>\d{8})(?P<uuid>[0-9a-zA-Z]{32})(?P<id>\d{3,4}(?:S\d+)?)$", stem)
    if m:
        return f"{m.group('date')}_{m.group('id')}"
    # 回退：若仅匹配到末尾 id，则返回 id
    # 回退：若仅匹配到末尾 id，则返回 id
    id_match = re.search(r"(\d{3,4}(?:S\d+)?)$", stem)
    if id_match:
        return id_match.group(1)
    # 最后回退到原有的替换非法字符策略
    return re.sub(r"[^A-Za-z0-9_.()-]+", "_", name)


def extract_identity_from_stem(stem: str) -> Optional[str]:
    """从文件 stem 中提取 identity（YYYYMMDD_ID），否则返回 None。

    目标匹配：`YYYYMMDD` + 32位 hex UUID + `ID` (3或4位数字，可选 `S` 后缀)。
    返回示例："20220119_011" 或 "20220119_011S99"。
    """
    m = re.match(r"^(?P<date>\d{8})(?P<uuid>[0-9a-zA-Z]{32})(?P<id>\d{3,4}(?:S\d+)?)$", stem)
    if m:
        return f"{m.group('date')}_{m.group('id')}"
    return None


def write_diff_result(result_root: Path, inner_name: str, pair_name: str, diff_lines: List[str], encoding: str) -> None:
    """将文件差异写入结果目录下对应文件名文件夹。

    Args:
        result_root: 结果根目录。
        inner_name: 归一化后的内部文件名，如 保证金参数表。
        pair_name: source/target 对比标识，用于 diff 文件命名。
        diff_lines: 需要写入 diff 文件的差异行列表。
        encoding: 写入 diff 文件时使用的编码。
    """
    folder = result_root / inner_name
    folder.mkdir(parents=True, exist_ok=True)
    diff_path = folder / f"{pair_name}.diff.txt"
    diff_path.write_text("\n".join(diff_lines), encoding=encoding, errors="replace")


def write_missing_result(result_root: Path, inner_name: str, message: str, encoding: str) -> None:
    """将缺失文件或不一致信息追加写入对应结果目录的 missing.txt。

    Args:
        result_root: 结果根目录。
        inner_name: 归一化后的内部文件名。
        message: 要写入 missing.txt 的信息。
        encoding: 写入 missing.txt 时使用的编码。
    """
    folder = result_root / inner_name
    folder.mkdir(parents=True, exist_ok=True)
    missing_path = folder / "missing.txt"
    with missing_path.open("a", encoding=encoding, errors="replace") as f:
        f.write(message + "\n")


def build_inner_file_map(root: Path) -> Dict[str, List[Path]]:
    """构建解压目录中文件名到 Path 列表的映射。"""
    file_map = defaultdict(list)
    for path in root.rglob("*"):
        if path.is_file():
            inner_name = normalize_inner_name(path.name)
            file_map[inner_name].append(path)
    return file_map


def compare_extracted_directories(
    source_root: Path,
    target_root: Path,
    result_root: Path,
    source_zip_name: str,
    target_zip_name: str,
    charset: Optional[str],
) -> Set[str]:
    """比较两个解压目录中的文件，并记录差异或缺失。

    Args:
        source_root: source zip 解压后的目录路径。
        target_root: target zip 解压后的目录路径。
        result_root: 差异结果保存根目录。
        source_zip_name: source zip 文件名。
        target_zip_name: target zip 文件名。
        charset: 读取文本文件时使用的编码。

    Returns:
        发现的不一致或者缺失的内部文件名集合。
    """
    inconsistent_names = set()
    source_files = build_inner_file_map(source_root)
    target_files = build_inner_file_map(target_root)

    # 取 source 和 target 中所有可能的内部文件名
    all_inner_names = set(source_files) | set(target_files)
    pair_id = sanitize_filename(f"{source_zip_name}")

    for name in sorted(all_inner_names):
        source_paths = source_files.get(name, [])
        target_paths = target_files.get(name, [])
        if not source_paths:
            write_missing_result(result_root, name, f"[{pair_id}] 未在 source 中找到文件: {name}", encoding=charset)
            print(f"缺少 source 文件: {name}")
            inconsistent_names.add(name)
            continue
        if not target_paths:
            write_missing_result(result_root, name, f"[{pair_id}] 未在 target 中找到文件: {name}", encoding=charset)
            print(f"缺少 target 文件: {name}")
            inconsistent_names.add(name)
            continue

        matched = False
        for source_path in source_paths:
            for target_path in target_paths:
                if compute_md5(source_path) == compute_md5(target_path):
                    matched = True
                else:
                    matched = True
                    inconsistent_names.add(name)
                    source_lines = source_path.read_text(encoding=charset, errors="replace").splitlines()
                    target_lines = target_path.read_text(encoding=charset, errors="replace").splitlines()
                    # 下面生成统一格式的 diff 行列表（unified diff）：
                    # - 使用 difflib.unified_diff 生成迭代器，每个元素为一行差异文本。
                    # - 由于我们传入了 lineterm=""，返回的行不包含额外的换行符，
                    #   所以将其转换为 list 后可以直接使用 "\n" 连接写入文件。
                    # - 将结果保存到 `diff_lines`，便于后续判断是否存在差异（if diff_lines）
                    #   并通过 `write_diff_result` 写入统一差异文件。
                    # - `fromfile` / `tofile` 我们使用相对路径以便 diff 标头清晰可读。
                    diff_lines = list(unified_diff(
                        source_lines,
                        target_lines,
                        fromfile=str(source_path.relative_to(source_root)),
                        tofile=str(target_path.relative_to(target_root)),
                        n=0,  # 不显示上下文行，只输出实际不同的行
                        lineterm="",
                    ))
                    if diff_lines:
                        write_diff_result(result_root, name, f"{pair_id}", diff_lines, encoding=charset)
                        print(f"文件内容不一致: {name} (来自 {source_zip_name} / {target_zip_name})")
        if not matched:
            inconsistent_names.add(name)

    return inconsistent_names


def compare_zip_pairs(
    source_index: Dict[str, List[Path]],
    target_index: Dict[str, List[Path]],
    result_root: Path,
    charset: Optional[str],
) -> Set[str]:
    """逐个日期 key 对 source/target zip 文件进行比较。

    Args:
        source_index: source 目录中按日期前缀分组的 zip 文件字典。
        target_index: target 目录中按日期前缀分组的 zip 文件字典。
        result_root: 差异结果保存根目录。
        charset: 读取文本时使用的编码。

    Returns:
        所有检测到的不一致内部文件名集合。
    """
    inconsistent_inner_names = set()
    all_keys = set(source_index) | set(target_index)
    for key in sorted(all_keys):
        source_list = source_index.get(key, [])
        target_list = target_index.get(key, [])

        if not source_list:
            print(f"source 中未发现文件: {key}")
            continue
        if not target_list:
            print(f"target 中未发现文件: {key}")
            inconsistent_inner_names.add(key)
            continue

        for source_zip in source_list:
            for target_zip in target_list:
                source_md5 = compute_md5(source_zip)
                src_id = extract_identity_from_stem(Path(source_zip).stem)
                target_md5 = compute_md5(target_zip)
                tgt_id = extract_identity_from_stem(Path(target_zip).stem)
                if src_id and tgt_id and src_id != tgt_id:
                    continue
                if source_md5 == target_md5:
                    print(f"文件 md5 一致: {key}")
                    continue
                print(f"文件 md5 不一致: {key}，正在比较内容")
                with tempfile.TemporaryDirectory() as source_temp, tempfile.TemporaryDirectory() as target_temp:
                    source_temp_path = Path(source_temp)
                    target_temp_path = Path(target_temp)
                    safe_extract(source_zip, source_temp_path,charset)
                    safe_extract(target_zip, target_temp_path,charset)
                    inner_inconsistencies = compare_extracted_directories(
                        source_temp_path,
                        target_temp_path,
                        result_root,
                        source_zip.name,
                        target_zip.name,
                        charset,
                    )
                    inconsistent_inner_names.update(inner_inconsistencies)
    return inconsistent_inner_names


def main() -> None:
    parser = argparse.ArgumentParser(description="按日期范围对比 source/target Zip 文件，并按相同文件名组织差异结果。")
    parser.add_argument("--config", default="config.yml", help="YAML 配置文件路径，默认 config.yml")
    parser.add_argument("--start-date", help="开始日期，格式 YYYYMMDD")
    parser.add_argument("--end-date", help="结束日期，格式 YYYYMMDD")
    args = parser.parse_args()

    config = parse_config(Path(args.config))
    source_dir = Path(config.get("source", ""))
    target_dir = Path(config.get("target", ""))
    result_dir = Path(config.get("result", "result"))
    default_trade_date = config.get("tradeDate")
    charset = config.get("charset") or "utf-8"

    # 解析日期范围，并输出当前执行参数
    start_date, end_date = parse_date_range(args.start_date, args.end_date, default_trade_date)
    print(f"开始日期: {start_date.strftime(DATE_FORMAT)}，结束日期: {end_date.strftime(DATE_FORMAT)}")
    print(f"source 目录: {source_dir}")
    print(f"target 目录: {target_dir}")
    print(f"结果目录: {result_dir}")

    result_dir.mkdir(parents=True, exist_ok=True)

    # 收集待比较 zip 文件并按日期前缀分组
    source_files = collect_zip_files(source_dir, start_date, end_date)
    target_files = collect_zip_files(target_dir, start_date, end_date)
    print(f"找到 source Zip 文件: {len(source_files)} 个，target Zip 文件: {len(target_files)} 个")

    source_index = build_zip_index(source_files)
    target_index = build_zip_index(target_files)

    # 对符合同一个日期前缀的 zip 文件进行内容对比
    inconsistent_inner_names = compare_zip_pairs(source_index, target_index, result_dir, charset)
    print("\n================ 比较完成 ================")
    print(f"共有 {len(inconsistent_inner_names)} 个文件不一致")
    if inconsistent_inner_names:
        print("不一致文件名:")
        for name in sorted(inconsistent_inner_names):
            print(f"- {name}")

if __name__ == "__main__":
    main()
