#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import re
import sys

def delete_procedures_from_package(package_file, list_file, output_file=None):
    """从Oracle包文件中删除指定的存储过程"""
    
    # 读取需要删除的存储过程列表
    with open(list_file, 'r', encoding='utf-8') as f:
        procedures_to_delete = {line.strip().upper() for line in f if line.strip()}
    
    print(f"需要删除 {len(procedures_to_delete)} 个存储过程")
    
    # 读取包文件
    with open(package_file, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # 查找并删除存储过程
    deleted_count = 0
    for proc_name in procedures_to_delete:
        # 构建匹配存储过程的正则表达式
        # 匹配从PROCEDURE/FUNCTION开始到下一个PROCEDURE/FUNCTION或END之间的内容
        pattern = rf'(?i)(?s)\s*PROCEDURE\s+{proc_name}\b.*?(?=\s*(?:PROCEDURE|FUNCTION|END\s+\w*\s*;))'
        
        # 查找并删除
        matches = re.findall(pattern, content)
        if matches:
            for match in matches:
                content = content.replace(match, '')
                deleted_count += 1
                print(f"已删除: {proc_name}")
        else:
            # 尝试匹配函数
            pattern = rf'(?i)(?s)\s*FUNCTION\s+{proc_name}\b.*?(?=\s*(?:PROCEDURE|FUNCTION|END\s+\w*\s*;))'
            matches = re.findall(pattern, content)
            if matches:
                for match in matches:
                    content = content.replace(match, '')
                    deleted_count += 1
                    print(f"已删除: {proc_name}")
            else:
                print(f"未找到: {proc_name}")
    
    # 清理多余的空行
    content = re.sub(r'\n{3,}', '\n\n', content)
    
    # 确定输出文件名
    if not output_file:
        output_file = package_file.replace('.sql', '_cleaned.sql')
    
    # 写入输出文件
    with open(output_file, 'w', encoding='utf-8') as f:
        f.write(content)
    
    print(f"\n完成！删除了 {deleted_count} 个存储过程")
    print(f"输出文件: {output_file}")

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("用法: python spDelete.py <package_file> <procedure_list_file> [output_file]")
        sys.exit(1)
    
    package_file = sys.argv[1]
    list_file = sys.argv[2]
    output_file = sys.argv[3] if len(sys.argv) > 3 else None
    
    delete_procedures_from_package(package_file, list_file, output_file)