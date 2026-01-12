import re
import os

def is_simple_select(select_sql):
    """
    判断SELECT语句是否为简单查询
    简单查询定义为：只有SELECT和FROM，没有WHERE、JOIN、GROUP BY等复杂子句
    """
    # 转换为小写方便检查，但使用原始字符串进行匹配
    sql_lower = select_sql.strip().lower()
    
    # 检查是否有复杂查询的关键字（忽略大小写）
    complex_patterns = [
        r'\bwhere\b',
        r'\bjoin\b',
        r'\bgroup\s+by\b',
        r'\border\s+by\b',
        r'\bhaving\b',
        r'\bunion\b',
        r'\bintersect\b',
        r'\bexcept\b',
        r'\blimit\b',
        r'\boffset\b',
        r'\bfetch\b',
        r'\bcase\b',
        r'\bwhen\b',
        r'\bthen\b',
        r'\belse\b',
        r'\bend\b',
        r'\bover\b',
        r'\bpartition\s+by\b',
        r'\bwindow\b',
        r'\bdistinct\b',
        r'\btop\b',
        r'\brownum\b'
    ]
    
    for pattern in complex_patterns:
        if re.search(pattern, sql_lower):
            return False
    
    # 检查是否包含函数调用（有括号）
    # 移除字符串常量避免误判
    sql_no_strings = re.sub(r"'[^']*'", "'STRING'", select_sql)
    sql_no_strings = re.sub(r'"[^"]*"', '"IDENTIFIER"', sql_no_strings)
    
    # 检查是否有函数调用（括号不在字符串中）
    if re.search(r'\w\s*\([^)]*\)', sql_no_strings):
        return False
    
    # 检查是否为简单的SELECT column1, column2 FROM table格式
    # 更灵活的正则表达式，支持多种情况
    simple_patterns = [
        # SELECT "col1", "col2" FROM table
        r'^\s*SELECT\s+("[^"]+"\s*,\s*)*"[^"]+"\s+FROM\s+[^;]+$',
        # SELECT "col1", "col2" FROM table;
        r'^\s*SELECT\s+("[^"]+"\s*,\s*)*"[^"]+"\s+FROM\s+[^;]+;\s*$',
        # SELECT t."col1", t."col2" FROM table t
        r'^\s*SELECT\s+(\w+\."([^"]+)"\s*,\s*)*\w+\."([^"]+)"\s+FROM\s+[^;]+$',
        # SELECT * FROM table
        r'^\s*SELECT\s+\*\s+FROM\s+[^;]+$'
    ]
    
    for pattern in simple_patterns:
        if re.match(pattern, select_sql, re.IGNORECASE):
            return True
    
    return False

def extract_table_info(select_sql):
    """
    从SELECT语句中提取表信息
    返回: (table_full_name, schema, table, alias)
    """
    # 查找FROM关键字及其后的内容，直到语句结束或遇到复杂关键字
    from_match = re.search(r'FROM\s+(.*?)(?:\s+(?:WHERE|GROUP BY|ORDER BY|HAVING|LIMIT|OFFSET|FETCH|$))', 
                         select_sql, re.IGNORECASE | re.DOTALL)
    
    if not from_match:
        # 如果没有匹配到复杂关键字，取整个FROM后面的内容
        from_match = re.search(r'FROM\s+(.*)', select_sql, re.IGNORECASE | re.DOTALL)
        if not from_match:
            return None, None, None, None
    
    table_part = from_match.group(1).strip()
    
    # 移除可能的分号
    table_part = table_part.rstrip(';').strip()
    
    # 提取别名（如果有）
    alias_match = re.search(r'(\S+(?:\s+AS\s+|\s+)(\S+))$', table_part, re.IGNORECASE)
    if alias_match:
        # 有别名的情况
        if ' as ' in alias_match.group(0).lower():
            # 使用AS关键字
            table_full_name = table_part[:table_part.lower().rfind(' as ')].strip()
            alias = alias_match.group(2)
        else:
            # 没有AS关键字，最后一个单词是别名
            parts = table_part.split()
            if len(parts) >= 2:
                table_full_name = ' '.join(parts[:-1])
                alias = parts[-1]
            else:
                table_full_name = table_part
                alias = None
    else:
        # 没有别名
        table_full_name = table_part
        alias = None
    
    # 提取模式名和表名
    table_full_name = table_full_name.strip()
    schema = None
    table = None
    
    if '.' in table_full_name:
        # 分割模式名和表名
        parts = table_full_name.split('.')
        if len(parts) == 2:
            schema = parts[0].strip('"')
            table = parts[1].strip('"')
        elif len(parts) > 2:
            # 处理database.schema.table的情况
            schema = parts[1].strip('"')
            table = parts[2].strip('"')
    
    return table_full_name, schema, table, alias

def transform_view_sql(sql_statement):
    """
    转换单个CREATE OR REPLACE VIEW语句
    """
    # 匹配CREATE OR REPLACE VIEW语句
    pattern = r'(CREATE\s+OR\s+REPLACE\s+VIEW\s+"[^"]+"\."[^"]+")(?:\s*\([^)]+\))?\s+AS\s+(.*?)(?:;\s*)?$'
    
    match = re.match(pattern, sql_statement, re.IGNORECASE | re.DOTALL)
    
    if not match:
        return sql_statement  # 不是CREATE OR REPLACE VIEW语句
    
    view_part, select_part = match.groups()
    
    # 标准化SELECT部分
    select_clean = select_part.strip()
    
    # 判断是否为简单查询
    if is_simple_select(select_clean):
        # 提取表信息
        table_full_name, schema, table, alias = extract_table_info(select_clean)
        
        if table_full_name:
            # 构建新的SELECT语句
            if alias:
                new_select = f'SELECT * FROM {table_full_name} {alias}'
            else:
                new_select = f'SELECT * FROM {table_full_name}'
            
            # 移除列名定义（总是移除，因为view_part不包含列名定义）
            new_sql = f'{view_part}\nAS\n{new_select};'
        else:
            # 无法提取表名，保持原样
            new_sql = sql_statement
    else:
        # 复杂查询，只移除列名定义
        # 检查原始SQL是否有列名定义
        if re.search(r'CREATE\s+OR\s+REPLACE\s+VIEW\s+"[^"]+"\."[^"]+"\s+\([^)]+\)', 
                    sql_statement, re.IGNORECASE):
            # 有列名定义，移除它
            new_sql = f'{view_part}\nAS\n{select_clean};'
        else:
            # 没有列名定义，保持原样
            new_sql = sql_statement
    
    return new_sql

def process_sql_content(sql_content):
    """
    处理整个SQL内容
    """
    # 分割SQL语句（以分号分隔）
    statements = []
    current_statement = ""
    in_string = False
    string_char = None
    
    for char in sql_content:
        # 处理字符串常量
        if char in ("'", '"'):
            if not in_string:
                in_string = True
                string_char = char
            elif string_char == char:
                in_string = False
                string_char = None
            current_statement += char
        elif char == ';' and not in_string:
            statements.append(current_statement.strip())
            current_statement = ""
        else:
            current_statement += char
    
    # 添加最后一个语句
    if current_statement.strip():
        statements.append(current_statement.strip())
    
    # 转换每个语句
    transformed_statements = []
    for stmt in statements:
        if re.match(r'^\s*CREATE\s+OR\s+REPLACE\s+VIEW', stmt, re.IGNORECASE):
            transformed = transform_view_sql(stmt)
            transformed_statements.append(transformed)
        else:
            transformed_statements.append(stmt)
    
    # 重新组合
    return '\n\n'.join(transformed_statements)

def process_sql_file(input_file, output_file=None):
    """
    处理SQL文件
    """
    # 读取文件
    with open(input_file, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # 处理内容
    transformed_content = process_sql_content(content)
    
    # 确定输出文件名
    if output_file is None:
        base, ext = os.path.splitext(input_file)
        output_file = f"{base}_transformed{ext}"
    
    # 写入输出文件
    with open(output_file, 'w', encoding='utf-8') as f:
        f.write(transformed_content)
    
    print(f"处理完成！输出文件: {output_file}")
    
    return transformed_content

def process_directory(input_dir, output_dir=None, file_pattern="*.sql"):
    """
    批量处理目录中的SQL文件
    """
    import glob
    
    if output_dir is None:
        output_dir = os.path.join(input_dir, "transformed")
    
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)
    
    # 查找所有SQL文件
    sql_files = glob.glob(os.path.join(input_dir, file_pattern))
    
    for sql_file in sql_files:
        filename = os.path.basename(sql_file)
        output_file = os.path.join(output_dir, filename)
        
        print(f"处理文件: {filename}")
        try:
            process_sql_file(sql_file, output_file)
        except Exception as e:
            print(f"处理文件 {filename} 时出错: {e}")

# 测试函数
def test():
    """
    测试函数
    """
    test_cases = [
        # 测试用例1: 简单查询，表名没有双引号
        ('''CREATE OR REPLACE VIEW "member"."tc_match" ("ID","NAME")
AS
SELECT "ID","NAME" FROM CLEAR.TC_MATCH;''',
        '''CREATE OR REPLACE VIEW "member"."tc_match"
AS
SELECT * FROM CLEAR.TC_MATCH;'''),
        
        # 测试用例2: 简单查询，表名有双引号
        ('''CREATE OR REPLACE VIEW "member"."tc_match2" ("ID","NAME")
AS
SELECT "ID","NAME" FROM "CLEAR"."TC_MATCH";''',
        '''CREATE OR REPLACE VIEW "member"."tc_match2"
AS
SELECT * FROM "CLEAR"."TC_MATCH";'''),
        
        # 测试用例3: 简单查询，带别名，表名没有双引号
        ('''CREATE OR REPLACE VIEW "member"."tc_match3" ("ID","NAME")
AS
SELECT t."ID", t."NAME" FROM CLEAR.TC_MATCH t;''',
        '''CREATE OR REPLACE VIEW "member"."tc_match3"
AS
SELECT * FROM CLEAR.TC_MATCH t;'''),
        
        # 测试用例4: 复杂查询，表名没有双引号
        ('''CREATE OR REPLACE VIEW "member"."complex_view" ("ID","COUNT","AVG_VALUE")
AS
SELECT 
    a."ID", 
    COUNT(*) as "COUNT",
    AVG(a."VALUE") as "AVG_VALUE"
FROM CLEAR.TC_TABLE a 
WHERE a."STATUS" = 'A' 
GROUP BY a."ID"
HAVING COUNT(*) > 1;''',
        '''CREATE OR REPLACE VIEW "member"."complex_view"
AS
SELECT 
    a."ID", 
    COUNT(*) as "COUNT",
    AVG(a."VALUE") as "AVG_VALUE"
FROM CLEAR.TC_TABLE a 
WHERE a."STATUS" = 'A' 
GROUP BY a."ID"
HAVING COUNT(*) > 1;'''),
        
        # 测试用例5: 已经是SELECT *，表名没有双引号
        ('''CREATE OR REPLACE VIEW "member"."star_view"
AS
SELECT * FROM CLEAR.ANOTHER_TABLE;''',
        '''CREATE OR REPLACE VIEW "member"."star_view"
AS
SELECT * FROM CLEAR.ANOTHER_TABLE;'''),
        
        # 测试用例6: 简单查询，没有模式名
        ('''CREATE OR REPLACE VIEW "member"."simple_table" ("COL1","COL2")
AS
SELECT "COL1","COL2" FROM SIMPLE_TABLE;''',
        '''CREATE OR REPLACE VIEW "member"."simple_table"
AS
SELECT * FROM SIMPLE_TABLE;'''),
        
        # 测试用例7: 复杂查询，包含WHERE子句，表名没有双引号
        ('''CREATE OR REPLACE VIEW "member"."filtered_view" ("ID","NAME","STATUS")
AS
SELECT "ID","NAME","STATUS" FROM CLEAR.TC_MATCH WHERE "STATUS" = 'ACTIVE';''',
        '''CREATE OR REPLACE VIEW "member"."filtered_view"
AS
SELECT "ID","NAME","STATUS" FROM CLEAR.TC_MATCH WHERE "STATUS" = 'ACTIVE';'''),
        
        # 测试用例8: 简单查询，多列，表名没有双引号
        ('''CREATE OR REPLACE VIEW "member"."user_info" ("ID","NAME","EMAIL","PHONE")
AS
SELECT "ID","NAME","EMAIL","PHONE" FROM CLEAR.USERS;''',
        '''CREATE OR REPLACE VIEW "member"."user_info"
AS
SELECT * FROM CLEAR.USERS;'''),
    ]
    
    print("开始测试...")
    print("=" * 80)
    
    all_passed = True
    for i, (input_sql, expected_output) in enumerate(test_cases, 1):
        print(f"\n测试用例 {i}:")
        print("-" * 40)
        print("输入:")
        print(input_sql)
        print("\n期望输出:")
        print(expected_output)
        
        actual_output = process_sql_content(input_sql)
        print("\n实际输出:")
        print(actual_output)
        
        # 规范化比较（移除空白差异）
        norm_expected = re.sub(r'\s+', ' ', expected_output.strip())
        norm_actual = re.sub(r'\s+', ' ', actual_output.strip())
        
        if norm_expected == norm_actual:
            print("✓ 测试通过")
        else:
            print("✗ 测试失败")
            all_passed = False
    
    print("\n" + "=" * 80)
    if all_passed:
        print("所有测试用例通过！")
    else:
        print("部分测试用例失败！")
    
    return all_passed

def debug_is_simple_select():
    """
    调试is_simple_select函数
    """
    test_sqls = [
        'SELECT "ID","NAME" FROM CLEAR.TC_MATCH',
        'SELECT "ID","NAME" FROM "CLEAR"."TC_MATCH"',
        'SELECT t."ID", t."NAME" FROM CLEAR.TC_MATCH t',
        'SELECT * FROM CLEAR.ANOTHER_TABLE',
        'SELECT "ID","NAME" FROM CLEAR.TC_MATCH WHERE "STATUS" = "A"',
        'SELECT a."ID", COUNT(*) FROM CLEAR.TC_TABLE a GROUP BY a."ID"',
    ]
    
    print("调试is_simple_select函数:")
    print("=" * 60)
    for sql in test_sqls:
        result = is_simple_select(sql)
        print(f"SQL: {sql}")
        print(f"结果: {result}")
        print("-" * 60)

# 主程序
if __name__ == "__main__":
    # 调试函数
    debug_is_simple_select()
    
    print("\n" + "=" * 80)
    print("运行测试用例...")
    test_passed = test()
    
    if test_passed:
        print("\n" + "=" * 80)
        print("使用说明:")
        print("1. 处理单个文件:")
        print("   process_sql_file('input.sql', 'output.sql')")
        print("\n2. 批量处理目录:")
        print("   process_directory('./sql_files', './transformed')")
        
        # 交互式处理
        print("\n" + "=" * 80)
        choice = input("是否要处理实际文件？(y/n): ")
        if choice.lower() == 'y':
            file_path = input("请输入SQL文件路径: ")
            if os.path.exists(file_path):
                process_sql_file(file_path)
            else:
                print("文件不存在！")
    else:
        print("测试未通过，请检查代码！")