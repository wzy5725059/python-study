#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
日志解析与Excel报表生成工具
支持从远程主机或本地目录获取日志文件
自动解析会员性能数据并生成Excel报表
"""

import gzip
import os
import re
import shutil
import sys
import glob
import argparse
from datetime import datetime, timedelta
from collections import defaultdict
from typing import Dict, List, Optional, Tuple, Any
import warnings
warnings.filterwarnings('ignore')

# 检查必需依赖
def check_dependencies():
    """检查必需的依赖库"""
    missing_deps = []
    
    # 检查 pandas
    try:
        import pandas as pd
    except ImportError:
        missing_deps.append("pandas")
    
    return missing_deps

# 在执行前检查依赖
missing = check_dependencies()
if missing:
    print(f"错误: 缺少必需的依赖库: {', '.join(missing)}")
    print("请安装依赖: pip install pandas")
    sys.exit(1)

# 现在导入依赖
import pandas as pd

# 尝试导入可选依赖
try:
    import openpyxl
    HAS_OPENPYXL = True
except ImportError:
    HAS_OPENPYXL = False
    print("警告: openpyxl 库未安装，Excel功能将不可用")
    print("如需Excel功能，请安装: pip install openpyxl")

try:
    import paramiko
    HAS_PARAMIKO = True
except ImportError:
    HAS_PARAMIKO = False
    print("警告: paramiko 库未安装，远程SSH功能将不可用")
    print("如需远程功能，请安装: pip install paramiko")


class LogParser:
    """日志解析器"""
    
    def __init__(self):
        # 编译正则表达式
        self.patterns = {
            'member': re.compile(r'会员\[(\d+)\]'),  # 匹配会员ID
            'table': re.compile(r'业务\[(.*?)\]'),   # 匹配表名
            'time': re.compile(r'整体时间：(\d+)'),  # 匹配整体时间
            'process_time': re.compile(r'处理时间：(\d+)'),  # 匹配处理时间
            'total_time': re.compile(r'会服结算数据打包文件生成完成！整体运行时间：(\d+)')  # 匹配打包完成时间
        }
    
    def parse_line(self, line: str, data: Dict[str, Dict[str, str]], log_date: str = None) -> None:
        """
        解析单行日志
        
        Args:
            line: 日志行
            data: 存储解析结果的数据结构
            log_date: 日志日期（用于过滤）
        """
        if log_date and log_date not in line:
            return
        
        # 检查是否有会员信息
        member_match = self.patterns['member'].search(line)
        if not member_match:
            # 检查整体打包时间（无会员信息的情况）
            total_match = self.patterns['total_time'].search(line)
            if total_match:
                time_ms = int(total_match.group(1))
                time_sec = time_ms / 1000.0
                data['99999'] = {
                    '会员': '总计',
                    '整体时间': f"{time_sec:.3f}"
                }
            return
        
        # 提取会员ID
        member_id = member_match.group(1)
        
        # 获取或创建会员数据字典
        member_data = data.get(member_id, {'会员': member_id})
        
        # 尝试匹配处理时间
        process_match = self.patterns['process_time'].search(line)
        if process_match:
            # 处理业务表的时间
            time_ms = int(process_match.group(1))
            time_sec = time_ms / 1000.0
            
            # 提取表名
            table_match = self.patterns['table'].search(line)
            if table_match:
                table_name = table_match.group(1)
                # 直接使用中文表名
                member_data[table_name] = f"{time_sec:.3f}"
        
        # 尝试匹配整体时间
        overall_match = self.patterns['time'].search(line)
        if overall_match:
            time_ms = int(overall_match.group(1))
            time_sec = time_ms / 1000.0
            member_data['整体时间'] = f"{time_sec:.3f}"
        
        # 更新数据
        data[member_id] = member_data
    
    def parse_file(self, file_path: str, data: Dict[str, Dict[str, str]], log_date: str = None) -> None:
        """
        解析整个日志文件
        
        Args:
            file_path: 日志文件路径
            data: 存储解析结果的数据结构
            log_date: 日志日期
        """
        try:
            print(f"正在解析文件: {file_path}")
            with open(file_path, 'r', encoding='utf-8') as f:
                for line_num, line in enumerate(f, 1):
                    line = line.strip()
                    if line:
                        self.parse_line(line, data, log_date)
            print(f"  完成解析，已处理 {line_num} 行")
        except FileNotFoundError:
            print(f"警告: 文件不存在: {file_path}")
        except UnicodeDecodeError:
            # 尝试其他编码
            try:
                print(f"尝试使用GBK编码解析: {file_path}")
                with open(file_path, 'r', encoding='gbk') as f:
                    for line_num, line in enumerate(f, 1):
                        line = line.strip()
                        if line:
                            self.parse_line(line, data, log_date)
                print(f"  完成解析，已处理 {line_num} 行")
            except Exception as e:
                print(f"解析文件时出错 {file_path}: {e}")
        except Exception as e:
            print(f"解析文件时出错 {file_path}: {e}")


class RemoteLogCollector:
    """远程日志收集器"""
    
    def __init__(self, username: str = 'root', password: str = None, key_path: str = None):
        """
        初始化远程收集器
        
        Args:
            username: SSH用户名
            password: SSH密码
            key_path: SSH私钥路径
        """
        if not HAS_PARAMIKO:
            raise ImportError("paramiko 库未安装，无法使用远程功能")
        
        self.username = username
        self.password = password
        self.key_path = key_path
        
    def collect_logs_from_host(self, host: str, log_dir: str, file_pattern: str,
                               local_dir: str, trade_date: Optional[str]) -> List[str]:
        """
        从远程主机收集日志文件
        
        Args:
            host: 主机IP
            log_dir: 远程日志目录
            file_pattern: 文件模式
            local_dir: 本地存储目录
            trade_date: 交易日
            
        Returns:
            下载的本地文件路径列表
        """
        local_files = []
        try:
            print(f"正在连接主机 {host}...")
            
            # 创建SSH客户端
            ssh = paramiko.SSHClient()
            ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            
            # 连接参数
            connect_kwargs = {'hostname': host, 'username': self.username, 'timeout': 30}
            if self.password:
                connect_kwargs['password'] = self.password
                auth_method = "密码"
            elif self.key_path:
                key_path_expanded = os.path.expanduser(self.key_path)
                key = paramiko.RSAKey.from_private_key_file(key_path_expanded)
                connect_kwargs['pkey'] = key
                auth_method = "密钥"
            else:
                auth_method = "无认证"
            
            # 建立连接
            print(f"  使用{auth_method}认证...")
            ssh.connect(**connect_kwargs)
            
            # 生成待下载的远程路径列表
            remote_paths: List[str] = []
            if trade_date:
                remote_file = file_pattern.replace('YYYYMMDD', trade_date)
                remote_paths.append(os.path.join(log_dir, remote_file))
            else:
                # 使用通配符列出所有符合模式的文件
                wildcard = file_pattern.replace('YYYYMMDD', '*')
                list_cmd = f'ls -1 {os.path.join(log_dir, wildcard)}'
                stdin, stdout, stderr = ssh.exec_command(list_cmd)
                out = stdout.read().decode().strip()
                if out:
                    for line in out.splitlines():
                        fname = os.path.basename(line.strip())
                        if fname:
                            remote_paths.append(os.path.join(log_dir, fname))

            if not remote_paths:
                print(f"警告: 没有在远程目录 {log_dir} 中找到匹配的文件")

            for remote_path in remote_paths:
                print(f"  检查远程文件: {remote_path}")
                # 检查文件是否存在
                stdin, stdout, stderr = ssh.exec_command(f'[ -f "{remote_path}" ] && echo "EXISTS" || echo "NOT_FOUND"')
                result = stdout.read().decode().strip()
                
                if result != "EXISTS":
                    print(f"警告: 远程文件不存在 {host}:{remote_path}")
                    ssh.close()
                    return local_files
                
                # 获取文件大小
                stdin, stdout, stderr = ssh.exec_command(f'stat -c%s "{remote_path}"')
                file_size = stdout.read().decode().strip()
                print(f"  文件大小: {int(file_size) // 1024} KB")
                
                # 创建本地目录
                os.makedirs(local_dir, exist_ok=True)
                
                # 下载文件
                local_file = os.path.join(local_dir, f"{host}_{os.path.basename(remote_file)}")
                
                print(f"  下载到本地: {local_file}")
                sftp = ssh.open_sftp()
                sftp.get(remote_path, local_file)
                sftp.close()
                
                local_files.append(local_file)
                print(f"  下载完成")
            
            ssh.close()
        except paramiko.AuthenticationException:
            print(f"认证失败: 无法连接到主机 {host}")
        except paramiko.SSHException as e:
            print(f"SSH连接错误 {host}: {e}")
        except Exception as e:
            print(f"从主机 {host} 收集日志时出错: {e}")
        
        return local_files


class LocalLogCollector:
    """本地日志收集器"""
    
    def __init__(self):
        pass

    def _decompress_gz(self, gz_path: str, temp_dir: str) -> Optional[str]:
        """将 .log.gz 解压到 temp_dir，返回解压后的文件路径"""
        try:
            os.makedirs(temp_dir, exist_ok=True)
            base = os.path.basename(gz_path)
            if base.lower().endswith('.gz'):
                out_name = base[:-3]  # 去掉 .gz
            else:
                out_name = base + '.decompressed'
            out_path = os.path.join(temp_dir, out_name)
            with gzip.open(gz_path, 'rb') as f_in, open(out_path, 'wb') as f_out:
                shutil.copyfileobj(f_in, f_out)
            print(f"    解压 {gz_path} -> {out_path}")
            return out_path
        except Exception as e:
            print(f"    解压失败 {gz_path}: {e}")
            return None
    
    def collect_logs_from_directory(self, local_dir: str, file_pattern: str,
                                    trade_date: Optional[str], temp_dir: Optional[str] = None) -> List[str]:
        """
        递归遍历目录，查找日志文件并对 .log.gz 解压。

        Args:
            local_dir: 起始目录
            file_pattern: 文件名模式，YYYYMMDD 将被替换（如果提供）
            trade_date: 交易日；为 None 时不按日期过滤，返回所有 `.log`/`.log.gz`
            temp_dir: 解压目录（默认使用日志所在目录）

        返回值为找到的文件路径列表，压缩包会返回解压后的路径。
        """
        local_files: List[str] = []
        if not os.path.isdir(local_dir):
            print(f"警告: 目录不存在 {local_dir}")
            return local_files

        expected_name = None
        if file_pattern and trade_date:
            expected_name = file_pattern.replace('YYYYMMDD', trade_date)

        print(f"递归搜索本地目录: {local_dir}")
        for root, dirs, files in os.walk(local_dir):
            for fname in files:
                full_path = os.path.join(root, fname)

                if fname.lower().endswith('.log.gz'):
                    target_dir = temp_dir or root
                    decompressed = self._decompress_gz(full_path, target_dir)
                    if decompressed:
                        local_files.append(decompressed)
                    continue

                if expected_name:
                    if fname == expected_name:
                        print(f"  匹配到文件: {full_path}")
                        local_files.append(full_path)
                        continue
                elif trade_date:
                    if trade_date in fname and fname.lower().endswith('.log'):
                        print(f"  包含交易日的日志: {full_path}")
                        local_files.append(full_path)
                        continue
                else:
                    if fname.lower().endswith('.log'):
                        print(f"  添加日志文件: {full_path}")
                        local_files.append(full_path)
                        continue

        print(f"共找到 {len(local_files)} 个日志文件（含解压后）")
        return local_files


class ExcelReportGenerator:
    """Excel报表生成器"""
    
    # 完整的表名列表（按照原始Java代码的顺序）
    TABLE_NAMES = [
        ('会员', '会员'),
        ('持仓表', '持仓表'),
        ('平仓盈亏表', '平仓盈亏表'),
        ('非优惠持仓明细表', '非优惠持仓明细表'),
        ('资金结算表', '资金结算表'),
        ('每日资金变动表', '每日资金变动表'),
        ('成交表', '成交表'),
        ('期权执行表', '期权执行表'),
        ('期权执行持仓变动明细表', '期权执行持仓变动明细表'),
        ('优惠组合持仓明细表', '优惠组合持仓明细表'),
        ('期权申请表', '期权申请表'),
        ('权利金收支表', '权利金收支表'),
        ('期权履约后自动对冲持仓表', '期权履约后自动对冲持仓表'),
        ('保证金参数表', '保证金参数表'),
        ('期货持仓明细表', '期货持仓明细表'),
        ('期权持仓明细表', '期权持仓明细表'),
        ('交易组合持仓保留资格表', '交易组合持仓保留资格表'),
        ('交易组合持仓明细表', '交易组合持仓明细表'),
        ('保证金优惠参数表', '保证金优惠参数表'),
        ('手续费参数表', '手续费参数表'),
        ('外汇汇率参数表', '外汇汇率参数表'),
        ('交割信息表', '交割信息表'),
        ('持仓汇总表', '持仓汇总表'),
        ('客户移仓明细表', '客户移仓明细表'),
        ('当月手续费汇总表', '当月手续费汇总表'),
        ('出入金明细表', '出入金明细表'),
        ('每日充抵资金变动明细表', '每日充抵资金变动明细表'),
        ('每日充抵资金查询', '每日充抵资金查询'),
        ('成交调整表', '成交调整表'),
        ('整体时间', '整体时间')
    ]
    
    def __init__(self, output_dir: str = './reports'):
        """
        初始化报表生成器
        
        Args:
            output_dir: 输出目录
        """
        self.output_dir = output_dir
        os.makedirs(output_dir, exist_ok=True)
        
    @staticmethod
    def custom_sort_key(member_id: str) -> Tuple[int, str]:
        """
        自定义排序键
        '总计'排在最后，其他按数字排序
        
        Args:
            member_id: 会员ID
            
        Returns:
            排序键
        """
        if member_id == '总计' or not member_id:
            return (2, '')
        try:
            return (0, int(member_id))
        except ValueError:
            return (1, member_id)
    
    def _prepare_dataframe(self, data: Dict[str, Dict[str, str]]) -> pd.DataFrame:
        """
        准备DataFrame
        
        Args:
            data: 解析后的数据
            
        Returns:
            处理好的DataFrame
        """
        rows = []
        
        for member_id, member_data in data.items():
            # 创建行数据
            row = {}
            
            # 设置会员列
            row['会员'] = member_data.get('会员', member_id)
            
            # 为每个表名设置值
            for chinese_name, _ in self.TABLE_NAMES[1:]:  # 跳过第一个'会员'
                if chinese_name in member_data:
                    row[chinese_name] = member_data[chinese_name]
                else:
                    row[chinese_name] = ''
            
            rows.append(row)
        
        # 创建DataFrame
        df = pd.DataFrame(rows)
        
        # 确保列的顺序正确
        column_order = [chinese_name for chinese_name, _ in self.TABLE_NAMES]
        df = df.reindex(columns=column_order)
        
        # 排序
        df['sort_key'] = df['会员'].apply(self.custom_sort_key)
        df = df.sort_values('sort_key').drop('sort_key', axis=1)
        
        return df
    
    def generate_excel(self, data: Dict[str, Dict[str, str]], trade_date: str, 
                      filename: str = None) -> str:
        """
        生成Excel报表
        
        Args:
            data: 解析后的数据
            trade_date: 交易日
            filename: 输出文件名
            
        Returns:
            生成的Excel文件路径
        """
        if not HAS_OPENPYXL:
            print("错误: openpyxl 库未安装，无法生成Excel文件")
            print("请安装: pip install openpyxl")
            return None
        
        if not data:
            print("警告: 没有数据可生成报表")
            return None
        
        print(f"正在生成Excel报表，共 {len(data)} 条记录...")
        
        # 准备DataFrame
        df = self._prepare_dataframe(data)
        
        # 生成文件名
        if not filename:
            filename = f"结算性能报表_{trade_date}.xlsx"
        
        output_path = os.path.join(self.output_dir, filename)
        
        # 写入Excel
        print(f"写入Excel文件: {output_path}")
        try:
            with pd.ExcelWriter(output_path, engine='openpyxl') as writer:
                sheet_name = trade_date if len(trade_date) <= 31 else trade_date[:31]
                df.to_excel(writer, sheet_name=sheet_name, index=False)
                
                # 调整列宽
                worksheet = writer.sheets[sheet_name]
                for column in worksheet.columns:
                    max_length = 0
                    column_letter = column[0].column_letter
                    for cell in column:
                        try:
                            if cell.value and len(str(cell.value)) > max_length:
                                max_length = len(str(cell.value))
                        except:
                            pass
                    adjusted_width = min(max_length + 2, 50)
                    worksheet.column_dimensions[column_letter].width = adjusted_width
            
            print(f"Excel报表生成完成")
            
            # 验证输出
            print(f"报表列名: {', '.join(df.columns[:5])}...")
            print(f"报表行数: {len(df)}")
            print(f"报表列数: {len(df.columns)}")
            
            return output_path
            
        except Exception as e:
            print(f"生成Excel文件时出错: {e}")
            import traceback
            traceback.print_exc()
            return None
    
    def generate_csv(self, data: Dict[str, Dict[str, str]], trade_date: str, 
                    filename: str = None) -> str:
        """
        生成CSV报表
        
        Args:
            data: 解析后的数据
            trade_date: 交易日
            filename: 输出文件名
            
        Returns:
            生成的CSV文件路径
        """
        if not data:
            print("警告: 没有数据可生成报表")
            return None
        
        print(f"正在生成CSV报表，共 {len(data)} 条记录...")
        
        # 准备DataFrame
        df = self._prepare_dataframe(data)
        
        # 生成文件名
        if not filename:
            filename = f"结算性能报表_{trade_date}.csv"
        elif not filename.endswith('.csv'):
            filename = filename.replace('.xlsx', '.csv')
        
        output_path = os.path.join(self.output_dir, filename)
        
        # 写入CSV
        print(f"写入CSV文件: {output_path}")
        try:
            # 使用utf-8-sig编码支持中文
            df.to_csv(output_path, index=False, encoding='utf-8-sig')
            print(f"CSV报表生成完成")
            
            # 验证输出
            print(f"报表列名: {', '.join(df.columns[:5])}...")
            print(f"报表行数: {len(df)}")
            print(f"报表列数: {len(df.columns)}")
            
            return output_path
        except Exception as e:
            print(f"生成CSV文件时出错: {e}")
            import traceback
            traceback.print_exc()
            return None

    def generate_summary_excel(self, rows: List[Dict[str, Any]], filename: str = None) -> str:
        """根据传入的汇总行生成Excel文件"""
        if not HAS_OPENPYXL:
            print("错误: openpyxl 库未安装，无法生成Excel文件")
            print("请安装: pip install openpyxl")
            return None

        if not rows:
            print("警告: 没有数据可生成报表")
            return None

        print(f"正在生成汇总Excel报表，共 {len(rows)} 条记录...")
        df = pd.DataFrame(rows)

        if not filename:
            filename = "结算性能汇总报表.xlsx"
        elif not filename.endswith('.xlsx'):
            filename = filename.replace('.csv', '.xlsx')

        output_path = os.path.join(self.output_dir, filename)
        print(f"写入Excel文件: {output_path}")
        try:
            with pd.ExcelWriter(output_path, engine='openpyxl') as writer:
                sheet_name = '汇总'
                df.to_excel(writer, sheet_name=sheet_name, index=False)
                worksheet = writer.sheets[sheet_name]
                for column in worksheet.columns:
                    max_length = 0
                    column_letter = column[0].column_letter
                    for cell in column:
                        try:
                            if cell.value and len(str(cell.value)) > max_length:
                                max_length = len(str(cell.value))
                        except:
                            pass
                    adjusted_width = min(max_length + 2, 50)
                    worksheet.column_dimensions[column_letter].width = adjusted_width

            print("汇总Excel报表生成完成")
            print(f"报表列名: {', '.join(df.columns[:5])}...")
            print(f"报表行数: {len(df)}")
            print(f"报表列数: {len(df.columns)}")
            return output_path
        except Exception as e:
            print(f"生成Excel文件时出错: {e}")
            import traceback
            traceback.print_exc()
            return None


def parse_arguments():
    """解析命令行参数"""
    parser = argparse.ArgumentParser(
        description='日志解析与报表生成工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
使用模式:
  模式1: 从远程主机获取日志
    --hosts 指定主机IP
    --log-dir 指定远程日志目录
  
  模式2: 从本地目录获取日志
    --local-dir 指定本地日志目录
    或使用 --local-file 指定单个文件

示例:
  # 模式1: 从远程主机获取
  python log_analyzer.py --hosts 192.168.1.101,192.168.1.102,192.168.1.103 \
                        --log-dir /var/log/settlement \
                        --file-pattern settlement_YYYYMMDD.log
  
  # 模式2: 从本地目录获取
  python log_analyzer.py --local-dir /data/logs/settlement \
                        --file-pattern settlement_YYYYMMDD.log \
                        --date 20240115
  
  # 模式2: 指定单个本地文件
  python log_analyzer.py --local-file /data/logs/settlement_20240115.log
  
  # 混合模式: 同时从远程和本地获取
  python log_analyzer.py --hosts 192.168.1.101 \
                        --log-dir /var/log/settlement \
                        --local-dir /data/backup_logs \
                        --file-pattern settlement_YYYYMMDD.log
  
  # CSV格式输出
  python log_analyzer.py --local-dir /data/logs/settlement \
                        --file-pattern settlement_YYYYMMDD.log \
                        --csv-only
        '''
    )
    
    # 模式选择参数
    mode_group = parser.add_argument_group('模式选择 (至少选择一种)')
    mode_group.add_argument('--hosts', 
                           help='目标主机IP地址，用逗号分隔 (远程模式)')
    mode_group.add_argument('--local-dir',
                           help='本地日志目录路径 (本地目录模式)')
    mode_group.add_argument('--local-file', action='append',
                           help='本地日志文件路径，可多次指定 (本地文件模式)')
    
    # 通用参数
    parser.add_argument('--log-dir',
                       help='远程主机上的日志目录路径 (远程模式必需)')
    
    parser.add_argument('--file-pattern',
                       help='日志文件名模式，YYYYMMDD会被替换为实际日期')
    
    parser.add_argument('--date', 
                       help='交易日 (格式: YYYYMMDD，未指定则扫描所有日志)')
    
    # SSH认证参数
    ssh_group = parser.add_argument_group('SSH认证参数 (远程模式)')
    ssh_group.add_argument('--username', default='root',
                          help='SSH用户名 (默认: root)')
    ssh_group.add_argument('--password', 
                          help='SSH密码 (如果不提供，将尝试使用密钥认证)')
    ssh_group.add_argument('--key-path', 
                          help='SSH私钥路径')
    
    # 输出参数
    output_group = parser.add_argument_group('输出参数')
    output_group.add_argument('--output-dir', default='./reports',
                             help='输出目录 (默认: ./reports)')
    output_group.add_argument('--output-filename',
                             help='输出文件名 (默认: 结算性能报表_YYYYMMDD.xlsx)')
    output_group.add_argument('--temp-dir', default='./temp_logs',
                             help='临时目录，用于存储下载的远程日志文件 (默认: ./temp_logs)')
    output_group.add_argument('--csv-only', action='store_true',
                             help='仅生成CSV格式报表（不需要openpyxl）')
    output_group.add_argument('--no-csv-fallback', action='store_true',
                             help='当Excel生成失败时不自动回退到CSV格式')
    
    # 其他参数
    parser.add_argument('--cleanup', action='store_true',
                       help='处理完成后清理临时文件')
    parser.add_argument('--verbose', '-v', action='store_true',
                       help='显示详细输出')
    parser.add_argument('--no-remote', action='store_true',
                       help='禁用远程模式，即使指定了hosts参数')
    parser.add_argument('--no-local', action='store_true',
                       help='禁用本地模式，即使指定了local-dir参数')
    
    return parser.parse_args()


def validate_arguments(args):
    """验证命令行参数"""
    errors = []
    
    # 检查是否指定了至少一种模式
    has_remote = args.hosts and not args.no_remote
    has_local_dir = args.local_dir and not args.no_local
    has_local_files = args.local_file and not args.no_local
    
    if not (has_remote or has_local_dir or has_local_files):
        errors.append("必须指定至少一种日志来源: --hosts, --local-dir, 或 --local-file")
    
    # 远程模式检查
    if has_remote:
        if not HAS_PARAMIKO:
            errors.append("远程模式需要 paramiko 库，请安装: pip install paramiko")
        if not args.log_dir:
            errors.append("远程模式需要指定 --log-dir")
        if not args.file_pattern:
            errors.append("远程模式需要指定 --file-pattern")
    
    # 本地目录模式检查
    if has_local_dir and not args.file_pattern:
        errors.append("本地目录模式需要指定 --file-pattern")
    
    # 认证检查
    if has_remote and not args.password and not args.key_path:
        print("警告: 未指定SSH密码或密钥路径，将尝试使用无密码登录")
    
    if errors:
        for error in errors:
            print(f"错误: {error}")
        return False
    
    return True


def get_trade_date(date_str: Optional[str] = None) -> Optional[str]:
    """
    获取交易日

    Args:
        date_str: 日期字符串 (YYYYMMDD)。未提供时返回 None，
                  此时工具不会按交易日过滤文件。

    Returns:
        交易日字符串或 None
    """
    if date_str:
        try:
            datetime.strptime(date_str, '%Y%m%d')
            return date_str
        except ValueError:
            print(f"错误: 日期格式不正确 {date_str}，应该为 YYYYMMDD")
            sys.exit(1)
    else:
        # 不自动取昨天，让调用方知道没有指定
        return None


def extract_date_from_filename(path: str) -> str:
    """从文件名中抓取 8 位日期，找不到就用 basename"""
    base = os.path.basename(path)
    m = re.search(r'(\d{8})', base)
    return m.group(1) if m else base


def collect_logs(args, trade_date: Optional[str]) -> List[str]:
    all_log_files = []

    if args.hosts and not args.no_remote:
        print(f"{'='*60}")
        print("远程模式: 从主机收集日志")
        print(f"{'='*60}")
        
        try:
            # 初始化远程收集器
            collector = RemoteLogCollector(args.username, args.password, args.key_path)
            
            # 分割主机列表
            hosts = [host.strip() for host in args.hosts.split(',')]
            
            # 从每台主机收集日志
            for i, host in enumerate(hosts, 1):
                print(f"\n[{i}/{len(hosts)}] 正在从主机 {host} 收集日志...")
                
                remote_files = collector.collect_logs_from_host(
                    host=host,
                    log_dir=args.log_dir,
                    file_pattern=args.file_pattern,
                    local_dir=args.temp_dir,
                    trade_date=trade_date
                )
                
                all_log_files.extend(remote_files)
        except ImportError as e:
            print(f"远程功能不可用: {e}")

    if args.local_dir and not args.no_local:
        print(f"\n{'='*60}")
        print("本地目录模式: 从本地目录搜索日志")
        print(f"{'='*60}")
        collector = LocalLogCollector()
        local_files = collector.collect_logs_from_directory(
            local_dir=args.local_dir,
            file_pattern=args.file_pattern,
            trade_date=trade_date,
            temp_dir=args.temp_dir
        )
        all_log_files.extend(local_files)

    # 本地文件模式
    if args.local_file and not args.no_local:
        print(f"\n{'='*60}")
        print("本地文件模式: 使用指定的本地文件")
        print(f"{'='*60}")
        
        for i, file_path in enumerate(args.local_file, 1):
            if os.path.isfile(file_path):
                print(f"[{i}/{len(args.local_file)}] 添加文件: {file_path}")
                all_log_files.append(file_path)
            else:
                print(f"[{i}/{len(args.local_file)}] 警告: 文件不存在: {file_path}")
    
    return all_log_files


def main():
    """主函数"""
    # 解析参数
    args = parse_arguments()
    
    # 验证参数
    if not validate_arguments(args):
        print("\n使用 --help 查看帮助信息")
        sys.exit(1)
    
    # 获取交易日
    trade_date = get_trade_date(args.date)  # 可能为 None
    log_date = None
    if trade_date:
        log_date = datetime.strptime(trade_date, '%Y%m%d').strftime('%Y-%m-%d')

    print(f"\n{'#'*70}")
    print(f"日志解析与报表生成工具")
    print(f"{'#'*70}")
    if trade_date:
        print(f"交易日: {trade_date} ({log_date})")
    else:
        print("交易日: 未指定（扫描所有符合条件的日志）")
    print(f"{'#'*70}\n")
    
    # 收集日志文件
    all_log_files = collect_logs(args, trade_date)
    if not all_log_files:
        print("\n错误: 未找到任何日志文件")
        sys.exit(1)

    print(f"\n共收集到 {len(all_log_files)} 个日志文件")
    for i, fp in enumerate(all_log_files, 1):
        print(f"  [{i}] {fp}")

    report_generator = ExcelReportGenerator(args.output_dir)
    output_filename = args.output_filename or "结算性能报表"

    output_file = None
    if args.mode == 'detail':
        # 原有明细流程
        parser = LogParser()
        per_file_data: Dict[str, Dict[str, Dict[str, str]]] = {}
        for log_file in all_log_files:
            file_data =parser.parse_file(log_file, defaultdict(dict), log_date)
            date_str = extract_date_from_filename(log_file)
            per_file_data[date_str] = file_data

        if args.csv_only:
            output_file = report_generator.generate_csv(per_file_data,
                                                       trade_date,
                                                       f"{output_filename}.csv")
        else:
            try:
                output_file = report_generator.generate_excel(per_file_data,
                                                             trade_date,
                                                             f"{output_filename}.xlsx")
                if not output_file and not args.no_csv_fallback:
                    print("Excel生成失败，尝试回退到CSV格式…")
                    output_file = report_generator.generate_csv(per_file_data,
                                                               trade_date,
                                                               f"{output_filename}.csv")
            except Exception as e:
                print(f"生成Excel文件时出错: {e}")
                if not args.no_csv_fallback:
                    print("尝试回退到CSV格式…")
                    output_file = report_generator.generate_csv(per_file_data,
                                                               trade_date,
                                                               f"{output_filename}.csv")
    else:
        # 汇总模式
        summary_parser = SummaryParser()
        rows: List[Dict[str, Any]] = []
        for log_file in all_log_files:
            row = summary_parser.parse_file(log_file)
            row['日期'] = extract_date_from_filename(log_file)
            rows.append(row)

        if args.csv_only:
            output_file = report_generator.generate_summary_csv(rows,
                                                               f"{output_filename}.csv")
        else:
            try:
                output_file = report_generator.generate_summary_excel(rows,
                                                                     f"{output_filename}.xlsx")
                if not output_file and not args.no_csv_fallback:
                    print("Excel生成失败，尝试回退到CSV格式…")
                    output_file = report_generator.generate_summary_csv(rows,
                                                                       f"{output_filename}.csv")
            except Exception as e:
                print(f"生成Excel文件时出错: {e}")
                if not args.no_csv_fallback:
                    print("尝试回退到CSV格式…")
                    output_file = report_generator.generate_summary_csv(rows,
                                                                       f"{output_filename}.csv")

    # 后续打印统计信息、清理临时文件等保持原样
    # …不再赘述...


if __name__ == '__main__':
    main()