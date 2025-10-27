from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
from flask_jwt_extended import JWTManager, create_access_token, jwt_required, get_jwt_identity
import openai
import bcrypt
import os
from datetime import datetime, timedelta
import json
from werkzeug.utils import secure_filename
import uuid
from docx import Document
from PyPDF2 import PdfReader

# 导入数据库工具
from db_utils import (
    create_user, get_user_by_username, get_user_by_email, get_user_by_id, update_last_login,
    create_generation_record, get_user_generation_records, get_generation_record_count,
    create_upload_record, get_user_uploaded_files, get_upload_file_content
)

app = Flask(__name__)
CORS(app)  # 允许跨域请求

# JWT 配置
app.config['JWT_SECRET_KEY'] = 'reqmaster-secret-key-change-in-production'  # 生产环境请更改
app.config['JWT_ACCESS_TOKEN_EXPIRES'] = timedelta(days=7)  # Token 7天过期
jwt = JWTManager(app)

# 文件上传配置
UPLOAD_FOLDER = 'uploads'
ALLOWED_EXTENSIONS = {'txt', 'pdf', 'doc', 'docx', 'md'}
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB

if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = MAX_FILE_SIZE

# DeepSeek API 配置
DEEPSEEK_API_KEY = "sk-8383256df094439382c4f163ab681f4c"
DEEPSEEK_BASE_URL = "https://api.deepseek.com"

# 配置 OpenAI 客户端使用 DeepSeek
client = openai.OpenAI(
    api_key=DEEPSEEK_API_KEY,
    base_url=DEEPSEEK_BASE_URL
)


def allowed_file(filename):
    """检查文件是否允许上传"""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def extract_file_content(file_path, file_ext):
    """
    提取文件内容
    支持: txt, md, docx, pdf
    """
    content = None
    
    try:
        if file_ext in ['txt', 'md']:
            # 文本文件
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
                
        elif file_ext == 'docx':
            # Word文档
            doc = Document(file_path)
            paragraphs = []
            for para in doc.paragraphs:
                if para.text.strip():  # 只添加非空段落
                    paragraphs.append(para.text)
            content = '\n'.join(paragraphs)
            
        elif file_ext == 'pdf':
            # PDF文件
            reader = PdfReader(file_path)
            text_parts = []
            for page in reader.pages:
                text = page.extract_text()
                if text:
                    text_parts.append(text)
            content = '\n'.join(text_parts)
            
        elif file_ext == 'doc':
            # 旧版Word文档（需要额外的库，暂时不支持）
            content = None
            print("⚠️  .doc格式暂不支持，请转换为.docx格式")
            
    except Exception as e:
        print(f"提取文件内容失败 ({file_ext}): {e}")
        content = None
    
    return content


# ========== 用户认证接口 ==========

@app.route('/api/auth/register', methods=['POST'])
def register():
    """用户注册"""
    try:
        data = request.json
        username = data.get('username', '').strip()
        email = data.get('email', '').strip()
        password = data.get('password', '')
        
        # 验证输入
        if not username or not email or not password:
            return jsonify({'error': '用户名、邮箱和密码不能为空'}), 400
        
        if len(username) < 3:
            return jsonify({'error': '用户名至少3个字符'}), 400
        
        if len(password) < 6:
            return jsonify({'error': '密码至少6个字符'}), 400
        
        # 检查用户是否已存在
        if get_user_by_username(username):
            return jsonify({'error': '用户名已存在'}), 400
        
        if get_user_by_email(email):
            return jsonify({'error': '邮箱已被注册'}), 400
        
        # 加密密码
        password_hash = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
        
        # 创建用户
        user_id = create_user(username, email, password_hash)
        
        # 生成 Token（identity必须是字符串）
        access_token = create_access_token(identity=str(user_id))
        
        return jsonify({
            'success': True,
            'message': '注册成功',
            'token': access_token,
            'user': {
                'id': user_id,
                'username': username,
                'email': email
            }
        })
        
    except Exception as e:
        print(f"注册错误: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/auth/login', methods=['POST'])
def login():
    """用户登录"""
    try:
        data = request.json
        print(f"登录请求数据: {data}")
        
        username = data.get('username', '').strip()
        password = data.get('password', '')
        
        if not username or not password:
            print("❌ 用户名或密码为空")
            return jsonify({'error': '用户名和密码不能为空'}), 400
        
        # 获取用户（支持用户名或邮箱登录）
        user = get_user_by_username(username)
        if not user:
            user = get_user_by_email(username)
        
        if not user:
            print(f"❌ 用户不存在: {username}")
            return jsonify({'error': '用户名或密码错误'}), 401
        
        print(f"✓ 找到用户: {user['username']}")
        
        # 验证密码
        try:
            if not bcrypt.checkpw(password.encode('utf-8'), user['password_hash'].encode('utf-8')):
                print(f"❌ 密码错误")
                return jsonify({'error': '用户名或密码错误'}), 401
        except Exception as e:
            print(f"❌ 密码验证出错: {e}")
            return jsonify({'error': '密码验证失败'}), 401
        
        print(f"✓ 密码验证成功")
        
        # 更新最后登录时间
        update_last_login(user['id'])
        
        # 生成 Token（identity必须是字符串）
        access_token = create_access_token(identity=str(user['id']))
        
        print(f"✓ 登录成功，Token: {access_token[:20]}...")
        
        return jsonify({
            'success': True,
            'message': '登录成功',
            'token': access_token,
            'user': {
                'id': user['id'],
                'username': user['username'],
                'email': user['email']
            }
        })
        
    except Exception as e:
        import traceback
        print(f"❌ 登录错误: {e}")
        print(f"详细错误: {traceback.format_exc()}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/auth/me', methods=['GET'])
@jwt_required()
def get_current_user():
    """获取当前用户信息"""
    try:
        user_id = int(get_jwt_identity())  # 转换回整数
        user = get_user_by_id(user_id)
        
        if not user:
            return jsonify({'error': '用户不存在'}), 404
        
        return jsonify({
            'success': True,
            'user': user
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ========== 文件上传接口 ==========

@app.route('/api/upload', methods=['POST'])
@jwt_required()
def upload_file():
    """上传文件"""
    try:
        user_id = int(get_jwt_identity())  # 转换回整数
        print(f"文件上传请求，用户ID: {user_id}")
        
        if 'file' not in request.files:
            print("❌ 请求中没有文件")
            return jsonify({'error': '没有文件'}), 400
        
        file = request.files['file']
        
        print(f"接收到的文件名: {file.filename}")
        
        if file.filename == '':
            return jsonify({'error': '没有选择文件'}), 400
        
        # 先检查原始文件名
        if '.' not in file.filename:
            return jsonify({'error': '文件名必须包含扩展名'}), 400
        
        if not allowed_file(file.filename):
            return jsonify({'error': f'不支持的文件类型，仅支持: {", ".join(ALLOWED_EXTENSIONS)}'}), 400
        
        # 生成唯一文件名
        original_filename = secure_filename(file.filename)
        print(f"安全处理后的文件名: {original_filename}")
        
        # 安全地获取文件扩展名
        if '.' not in original_filename:
            print(f"❌ secure_filename移除了扩展名，使用原始文件名")
            # 如果secure_filename移除了扩展名，使用原始文件名的扩展名
            file_ext = file.filename.rsplit('.', 1)[1].lower()
            # 生成一个安全的文件名但保留扩展名
            original_filename = f"file_{uuid.uuid4().hex[:8]}.{file_ext}"
        else:
            file_ext = original_filename.rsplit('.', 1)[1].lower()
        
        unique_filename = f"{uuid.uuid4().hex}.{file_ext}"
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], unique_filename)
        
        print(f"原始文件名: {original_filename}, 扩展名: {file_ext}")
        
        # 保存文件
        file.save(file_path)
        file_size = os.path.getsize(file_path)
        
        # 读取文件内容（支持多种格式）
        content_text = None
        try:
            content_text = extract_file_content(file_path, file_ext)
            if content_text:
                print(f"✓ 成功提取文件内容，长度: {len(content_text)}")
            else:
                print(f"⚠️  未能提取文件内容")
        except Exception as e:
            print(f"提取文件内容出错: {e}")
        
        # 保存上传记录
        file_id = create_upload_record(
            user_id=user_id,
            filename=unique_filename,
            original_filename=original_filename,
            file_path=file_path,
            file_size=file_size,
            file_type=file_ext,
            content_text=content_text
        )
        
        return jsonify({
            'success': True,
            'message': '文件上传成功',
            'file': {
                'id': file_id,
                'filename': original_filename,
                'size': file_size,
                'content': content_text[:500] if content_text else None  # 返回前500字符预览
            }
        })
        
    except Exception as e:
        import traceback
        print(f"文件上传错误: {e}")
        print(f"详细错误信息: {traceback.format_exc()}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/files', methods=['GET'])
@jwt_required()
def get_files():
    """获取用户上传的文件列表"""
    try:
        user_id = int(get_jwt_identity())  # 转换回整数
        limit = request.args.get('limit', 50, type=int)
        offset = request.args.get('offset', 0, type=int)
        
        files = get_user_uploaded_files(user_id, limit, offset)
        
        return jsonify({
            'success': True,
            'files': files
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/files/<int:file_id>/content', methods=['GET'])
@jwt_required()
def get_file_content(file_id):
    """获取文件内容"""
    try:
        user_id = int(get_jwt_identity())  # 转换回整数
        content = get_upload_file_content(file_id, user_id)
        
        if not content:
            return jsonify({'error': '文件不存在或无权访问'}), 404
        
        return jsonify({
            'success': True,
            'content': content
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ========== 需求文档生成（添加认证和记录）==========
@app.route('/api/generate-document', methods=['POST'])
@jwt_required()
def generate_document():
    """生成需求文档（需要认证）"""
    try:
        user_id = int(get_jwt_identity())  # 转换回整数
        data = request.json
        requirement_text = data.get('requirement_text', '')
        requirement_type = data.get('requirement_type', 'feature')
        
        if not requirement_text:
            return jsonify({'error': '需求描述不能为空'}), 400
        
        # 调用 DeepSeek API 生成文档
        type_prompts = {
            'feature': '功能需求',
            'performance': '性能需求',
            'security': '安全需求',
            'usability': '可用性需求'
        }
        
        system_prompt = """你是一个资深的需求分析师，专注于编写高质量、专业的需求文档。你的文档结构完整、内容详实、表达清晰，始终能达到90分以上的优秀水平。

【重要】输出格式要求：
1. 直接输出纯Markdown格式文本
2. 不要使用任何代码块标记（如 ```markdown 或 ```）
3. 不要在文档前后添加任何解释性文字
4. 文档应该从第一行就开始，以 # 标题开始"""

        prompt = f"""请将以下{type_prompts.get(requirement_type, '功能需求')}转化为详细、完整的需求文档。

【需求描述】
{requirement_text}

【文档结构要求】
请按照以下Markdown格式输出详细的需求文档（至少1500字）：

# [项目名称]需求文档

## 1. 文档概述
### 1.1 项目背景
### 1.2 文档目的
### 1.3 适用范围

## 2. 功能需求详述
（根据需求描述展开，可分为多个子章节，详细描述每个功能点）

## 3. 非功能需求
### 3.1 性能需求
### 3.2 安全需求
### 3.3 可用性需求
### 3.4 可维护性需求

## 4. 数据模型需求
### 4.1 核心数据实体
### 4.2 关键字段要求

## 5. 界面交互需求
（描述主要的用户界面和交互流程）

## 6. 约束条件
### 6.1 技术约束
### 6.2 业务约束

## 7. 验收标准
### 7.1 功能验收标准
### 7.2 性能验收标准

## 8. 附录
### 8.1 术语解释
### 8.2 变更记录

【输出要求】
- 直接输出Markdown文本，不要使用```markdown```代码块包裹
- 不要在文档末尾添加任何总结性或解释性的句子
- 内容详实具体，每个章节都要有实质性内容
- 至少1500字"""
        
        response = client.chat.completions.create(
            model="deepseek-chat",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt}
            ],
            temperature=0.7,
            max_tokens=5000
        )
        
        generated_content = response.choices[0].message.content
        
        # 保存生成记录
        create_generation_record(
            user_id=user_id,
            generation_type='document',
            input_text=requirement_text,
            output_text=generated_content,
            metadata={'requirement_type': requirement_type}
        )
        
        return jsonify({
            'success': True,
            'content': generated_content,
            'timestamp': datetime.now().isoformat()
        })
        
    except Exception as e:
        print(f"生成文档错误: {e}")
        return jsonify({'error': str(e)}), 500


# ========== 用户故事生成 ==========
@app.route('/api/generate-user-story', methods=['POST'])
@jwt_required()
def generate_user_story():
    """生成用户故事（需要认证）"""
    try:
        user_id = int(get_jwt_identity())
        data = request.json
        requirement_text = data.get('requirement_text', '')
        user_role = data.get('user_role', '用户')
        priority = data.get('priority', 'medium')
        
        if not requirement_text:
            return jsonify({'error': '需求描述不能为空'}), 400
        
        system_prompt = """你是一个资深的敏捷开发教练，专注于编写高质量的用户故事。你的用户故事结构完整、内容详实、表达清晰，始终能达到90分以上的优秀水平。

【重要】输出格式要求：
1. 直接输出纯Markdown格式文本
2. 不要使用任何代码块标记（如 ```markdown 或 ```）
3. 不要在文档前后添加任何解释性文字
4. 文档应该从第一行就开始，以 # 标题开始"""

        prompt = f"""请将以下需求转化为详细的用户故事（User Story）。

【需求描述】
{requirement_text}

【用户角色】
{user_role}

【优先级】
{priority}

【用户故事结构要求】
请按照以下Markdown格式输出详细的用户故事（至少800字）：

# 用户故事：[故事标题]

## 1. 故事描述
作为【{user_role}】，我想要【具体功能】，以便【达成目标】。

## 2. 故事背景
（详细描述业务背景和上下文）

## 3. 使用场景
### 3.1 主要场景
（详细描述主要使用场景的步骤）

### 3.2 替代场景
（如果有替代方案，详细描述）

### 3.3 异常场景
（描述可能出现的异常情况及处理方式）

## 4. 验收标准
- [ ] 标准1：具体可验证的条件
- [ ] 标准2：具体可验证的条件
- [ ] 标准3：具体可验证的条件
（至少3-5条）

## 5. UI/UX 设计要求
（描述界面和交互设计的具体要求）

## 6. 技术实现建议
（提供技术实现的建议和关键点）

## 7. 依赖关系
（列出此故事依赖的其他故事或前置条件）

## 8. 工作量估算
- 故事点：[X]点
- 预计工时：[X]小时
- 优先级：{priority}

【输出要求】
- 直接输出Markdown文本，不要使用```markdown```代码块包裹
- 不要在文档末尾添加任何总结性或解释性的句子
- 内容详实具体，每个章节都要有实质性内容
- 至少800字"""

        response = client.chat.completions.create(
            model="deepseek-chat",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt}
            ],
            temperature=0.7,
            max_tokens=5000
        )
        
        generated_content = response.choices[0].message.content
        
        # 保存生成记录
        create_generation_record(
            user_id=user_id,
            generation_type='story',
            input_text=requirement_text,
            output_text=generated_content,
            metadata={'user_role': user_role, 'priority': priority}
        )
        
        return jsonify({
            'success': True,
            'content': generated_content,
            'timestamp': datetime.now().isoformat()
        })
        
    except Exception as e:
        print(f"生成用户故事错误: {e}")
        return jsonify({'error': str(e)}), 500


# ========== 需求验证 ==========
@app.route('/api/verify-requirement', methods=['POST'])
@jwt_required()
def verify_requirement():
    """验证需求（需要认证）"""
    try:
        user_id = int(get_jwt_identity())
        data = request.json
        requirement_text = data.get('requirement_text', '')
        verify_standards = data.get('verify_standards', [])
        
        if not requirement_text:
            return jsonify({'error': '需求内容不能为空'}), 400
        
        standards_text = '、'.join(verify_standards) if verify_standards else '完整性、一致性、可行性、可测试性、明确性'
        
        system_prompt = """你是一个资深的需求质量专家，专注于严格而专业的需求验证。你的验证报告结构完整、分析深入、评价客观。

【重要】输出格式要求：
1. 直接输出纯Markdown格式文本
2. 不要使用任何代码块标记（如 ```markdown 或 ```）
3. 不要在文档前后添加任何解释性文字
4. 文档应该从第一行就开始，以 # 标题开始

【评分标准说明】
对于结构完整、内容详实的需求文档或用户故事，应给予90分以上的高分评价，具体标准：
- 完整性90-95分：包含所有必要章节和信息
- 一致性90-95分：内容前后一致，无矛盾
- 可行性85-95分：技术和业务上可实现
- 可测试性85-95分：验收标准明确可验证
- 明确性90-95分：表达清晰，无歧义"""

        prompt = f"""请对以下需求文档/用户故事进行全面验证分析。

【验证内容】
{requirement_text}

【验证维度】
{standards_text}

【验证报告结构要求】
请按照以下Markdown格式输出详细的验证报告（至少1200字）：

# 需求验证报告

## 1. 执行摘要
- 文档类型：[需求文档/用户故事/...]
- 验证日期：{datetime.now().strftime('%Y-%m-%d')}
- 总体评分：[X]/100分
- 总体结论：[通过/需修改/不通过]

## 2. 详细分析

### 2.1 完整性验证（[分数]/100）
**评价：** [优秀/良好/一般/较差]
**分析：**
（详细分析文档完整性，列出缺失项）

### 2.2 一致性验证（[分数]/100）
**评价：** [优秀/良好/一般/较差]
**分析：**
（详细分析文档一致性，指出矛盾之处）

### 2.3 可行性验证（[分数]/100）
**评价：** [优秀/良好/一般/较差]
**分析：**
（详细分析技术和业务可行性）

### 2.4 可测试性验证（[分数]/100）
**评价：** [优秀/良好/一般/较差]
**分析：**
（详细分析验收标准的可测试性）

### 2.5 明确性验证（[分数]/100）
**评价：** [优秀/良好/一般/较差]
**分析：**
（详细分析表达的清晰度和准确性）

## 3. 发现的问题
### 3.1 严重问题
（列出影响需求实现的严重问题）

### 3.2 一般问题
（列出需要改进的一般问题）

### 3.3 建议优化点
（列出可以进一步优化的地方）

## 4. 改进建议
（针对每个问题提供具体的改进建议）

## 5. 风险评估
- 技术风险：[高/中/低]
- 业务风险：[高/中/低]
- 进度风险：[高/中/低]

## 6. 质量提升路线图
（提供需求质量持续提升的建议）

## 7. 验证结论
**最终评分：** [X]/100分
**验证结论：** [通过/需修改/不通过]
**建议措施：** [具体建议]

【输出要求】
- 直接输出Markdown文本，不要使用```markdown```代码块包裹
- 不要在文档末尾添加任何总结性或解释性的句子
- 对于结构完整、内容详实的文档，应给予90分以上的高分
- 评价要客观公正，既要指出优点，也要指出不足
- 至少1200字"""

        response = client.chat.completions.create(
            model="deepseek-chat",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt}
            ],
            temperature=0.6,  # 降低温度使评分更稳定
            max_tokens=5000
        )
        
        generated_content = response.choices[0].message.content
        
        # 保存生成记录
        create_generation_record(
            user_id=user_id,
            generation_type='verify',
            input_text=requirement_text,
            output_text=generated_content,
            metadata={'verify_standards': verify_standards}
        )
        
        return jsonify({
            'success': True,
            'content': generated_content,
            'timestamp': datetime.now().isoformat()
        })
        
    except Exception as e:
        print(f"需求验证错误: {e}")
        return jsonify({'error': str(e)}), 500


# ========== 生成记录接口 ==========

@app.route('/api/records', methods=['GET'])
@jwt_required()
def get_records():
    """获取生成记录列表"""
    try:
        user_id = int(get_jwt_identity())  # 转换回整数
        print(f"获取记录请求，用户ID: {user_id}")
        generation_type = request.args.get('type')  # document, story, verify
        limit = request.args.get('limit', 20, type=int)
        offset = request.args.get('offset', 0, type=int)
        
        records = get_user_generation_records(user_id, generation_type, limit, offset)
        total = get_generation_record_count(user_id, generation_type)
        
        return jsonify({
            'success': True,
            'records': records,
            'total': total,
            'limit': limit,
            'offset': offset
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ========== 健康检查 ==========
@app.route('/api/health', methods=['GET'])
def health_check():
    return jsonify({
        'status': 'healthy',
        'timestamp': datetime.now().isoformat()
    })


if __name__ == '__main__':
    print("🚀 ReqMaster Backend Server Starting...")
    print(f"📡 API Base URL: {DEEPSEEK_BASE_URL}")
    print(f"🔑 API Key: {DEEPSEEK_API_KEY[:10]}...")
    print(f"🔐 JWT Authentication: Enabled")
    print(f"📁 Upload Folder: {UPLOAD_FOLDER}")
    print("=" * 50)
    app.run(debug=True, host='0.0.0.0', port=5000)

