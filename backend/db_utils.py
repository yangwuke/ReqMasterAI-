"""
数据库工具类
"""
import pymysql
from pymysql.cursors import DictCursor
from contextlib import contextmanager
import os

# 数据库配置
DB_CONFIG = {
    'host': os.getenv('DB_HOST', 'localhost'),
    'port': int(os.getenv('DB_PORT', 3306)),
    'user': os.getenv('DB_USER', 'root'),
    'password': os.getenv('DB_PASSWORD', 'root'),
    'database': os.getenv('DB_NAME', 'reqmaster'),
    'charset': 'utf8mb4',
    'cursorclass': DictCursor
}


@contextmanager
def get_db_connection():
    """获取数据库连接（上下文管理器）"""
    connection = pymysql.connect(**DB_CONFIG)
    try:
        yield connection
        connection.commit()
    except Exception as e:
        connection.rollback()
        raise e
    finally:
        connection.close()


def init_database():
    """初始化数据库（执行database.sql）"""
    try:
        # 首先连接到MySQL服务器（不指定数据库）
        config = DB_CONFIG.copy()
        config.pop('database')
        
        with pymysql.connect(**config) as connection:
            with connection.cursor() as cursor:
                # 读取并执行SQL文件
                with open('database.sql', 'r', encoding='utf-8') as f:
                    sql_script = f.read()
                    # 分割多条SQL语句
                    statements = sql_script.split(';')
                    for statement in statements:
                        statement = statement.strip()
                        if statement:
                            cursor.execute(statement)
            connection.commit()
        
        print("✅ 数据库初始化成功！")
        return True
    except Exception as e:
        print(f"❌ 数据库初始化失败: {e}")
        return False


# ========== 用户相关操作 ==========

def create_user(username, email, password_hash):
    """创建用户"""
    with get_db_connection() as conn:
        with conn.cursor() as cursor:
            sql = "INSERT INTO users (username, email, password_hash) VALUES (%s, %s, %s)"
            cursor.execute(sql, (username, email, password_hash))
            return cursor.lastrowid


def get_user_by_username(username):
    """通过用户名获取用户"""
    with get_db_connection() as conn:
        with conn.cursor() as cursor:
            sql = "SELECT * FROM users WHERE username = %s"
            cursor.execute(sql, (username,))
            return cursor.fetchone()


def get_user_by_email(email):
    """通过邮箱获取用户"""
    with get_db_connection() as conn:
        with conn.cursor() as cursor:
            sql = "SELECT * FROM users WHERE email = %s"
            cursor.execute(sql, (email,))
            return cursor.fetchone()


def get_user_by_id(user_id):
    """通过ID获取用户"""
    with get_db_connection() as conn:
        with conn.cursor() as cursor:
            sql = "SELECT id, username, email, created_at, last_login FROM users WHERE id = %s"
            cursor.execute(sql, (user_id,))
            return cursor.fetchone()


def update_last_login(user_id):
    """更新最后登录时间"""
    with get_db_connection() as conn:
        with conn.cursor() as cursor:
            sql = "UPDATE users SET last_login = CURRENT_TIMESTAMP WHERE id = %s"
            cursor.execute(sql, (user_id,))


# ========== 生成记录相关操作 ==========

def create_generation_record(user_id, generation_type, input_text, output_text, metadata=None):
    """创建生成记录"""
    with get_db_connection() as conn:
        with conn.cursor() as cursor:
            sql = """INSERT INTO generation_records 
                     (user_id, generation_type, input_text, output_text, metadata) 
                     VALUES (%s, %s, %s, %s, %s)"""
            import json
            metadata_json = json.dumps(metadata) if metadata else None
            cursor.execute(sql, (user_id, generation_type, input_text, output_text, metadata_json))
            return cursor.lastrowid


def get_user_generation_records(user_id, generation_type=None, limit=50, offset=0):
    """获取用户的生成记录"""
    with get_db_connection() as conn:
        with conn.cursor() as cursor:
            if generation_type:
                sql = """SELECT id, generation_type, input_text, output_text, metadata, created_at 
                         FROM generation_records 
                         WHERE user_id = %s AND generation_type = %s 
                         ORDER BY created_at DESC LIMIT %s OFFSET %s"""
                cursor.execute(sql, (user_id, generation_type, limit, offset))
            else:
                sql = """SELECT id, generation_type, input_text, output_text, metadata, created_at 
                         FROM generation_records 
                         WHERE user_id = %s 
                         ORDER BY created_at DESC LIMIT %s OFFSET %s"""
                cursor.execute(sql, (user_id, limit, offset))
            return cursor.fetchall()


def get_generation_record_count(user_id, generation_type=None):
    """获取生成记录数量"""
    with get_db_connection() as conn:
        with conn.cursor() as cursor:
            if generation_type:
                sql = "SELECT COUNT(*) as count FROM generation_records WHERE user_id = %s AND generation_type = %s"
                cursor.execute(sql, (user_id, generation_type))
            else:
                sql = "SELECT COUNT(*) as count FROM generation_records WHERE user_id = %s"
                cursor.execute(sql, (user_id,))
            result = cursor.fetchone()
            return result['count'] if result else 0


# ========== 文件上传相关操作 ==========

def create_upload_record(user_id, filename, original_filename, file_path, file_size, file_type, content_text=None):
    """创建文件上传记录"""
    with get_db_connection() as conn:
        with conn.cursor() as cursor:
            sql = """INSERT INTO uploaded_files 
                     (user_id, filename, original_filename, file_path, file_size, file_type, content_text) 
                     VALUES (%s, %s, %s, %s, %s, %s, %s)"""
            cursor.execute(sql, (user_id, filename, original_filename, file_path, file_size, file_type, content_text))
            return cursor.lastrowid


def get_user_uploaded_files(user_id, limit=50, offset=0):
    """获取用户的上传文件列表"""
    with get_db_connection() as conn:
        with conn.cursor() as cursor:
            sql = """SELECT id, filename, original_filename, file_size, file_type, created_at 
                     FROM uploaded_files 
                     WHERE user_id = %s 
                     ORDER BY created_at DESC LIMIT %s OFFSET %s"""
            cursor.execute(sql, (user_id, limit, offset))
            return cursor.fetchall()


def get_upload_file_content(file_id, user_id):
    """获取上传文件的内容"""
    with get_db_connection() as conn:
        with conn.cursor() as cursor:
            sql = "SELECT content_text FROM uploaded_files WHERE id = %s AND user_id = %s"
            cursor.execute(sql, (file_id, user_id))
            result = cursor.fetchone()
            return result['content_text'] if result else None


if __name__ == '__main__':
    # 初始化数据库
    init_database()

