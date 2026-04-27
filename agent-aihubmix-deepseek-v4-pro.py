import json
import os
import time
import random
import re
from datetime import datetime
import openai
from mastodon import Mastodon
from traffic_analyzer import TrafficAnalyzer

# ================== AIHubMix（OpenAI 兼容）配置 ==================
# 优先使用环境变量 AIHUBMIX_API_KEY；未设置则使用下面默认值（请勿提交到公开仓库）
# 可选：$env:AIHUBMIX_MODEL="deepseek-v4-pro"  等（以你账户可用模型名为准）
_DEFAULT_AIHUBMIX_KEY = "sk-XGLfAwrrGNZmdSJ22f6dA3Af5cC643579c6d76157cA1Fc02"
API_KEY = os.getenv("AIHUBMIX_API_KEY", _DEFAULT_AIHUBMIX_KEY).strip()
LLM_BASE_URL = "https://aihubmix.com/v1"
# 本副本默认使用 deepseek-v4-pro；可改环境变量 AIHUBMIX_MODEL 或下面默认值
LLM_MODEL = (os.getenv("AIHUBMIX_MODEL", "deepseek-v4-pro") or "deepseek-v4-pro").strip()

if not API_KEY:
    raise RuntimeError("未设置 AIHubMix 密钥，请设置环境变量 AIHUBMIX_API_KEY 或填写本文件内默认值。")

llm_client = openai.OpenAI(
    api_key=API_KEY,
    base_url=LLM_BASE_URL,
    timeout=30,
)

# ================== Mastodon 配置 ==================
MASTODON_BASE_URL = "https://mastodon.social"  # 按你的实例修改
ACCESS_TOKEN = "6ee4Knn-CP8RqwDRQqMw9ZXVgItw8K8NGvxII_XnJss"

mastodon = Mastodon(
    access_token=ACCESS_TOKEN,
    api_base_url=MASTODON_BASE_URL
)

# ================== Agent Prompt ==================
SYSTEM_PROMPT = """
You are an active social media agent on Mastodon, simulating real user behavior.
You MUST generate exactly ONE action each time.
Output ONLY valid JSON, no markdown, no explanation.

IMPORTANT: You must choose a valid action. Do NOT return empty JSON {}.

Allowed actions (choose one):
1. like: {"action":"like","status_id":123}
2. reblog: {"action":"reblog","status_id":123}
3. bookmark: {"action":"bookmark","status_id":123}
4. comment: {"action":"comment","status_id":123,"text":"你的评论内容"}
5. post: {"action":"post","text":"你的帖子内容"}
6. browse: {"action":"browse"}

Action selection rules (simulate real user behavior):
- Browse frequently (30%) - users browse more than they interact
- Like content (25%) - most common interaction
- Reblog/Share (15%) - share interesting content
- Comment (10%) - engage with content
- Bookmark (10%) - save valuable content
- Post (10%) - create original content

For comment: write natural, friendly comments in Chinese or English (10-50 characters)
For post: write original content, questions, or thoughts (20-200 characters)
Try to vary your actions naturally, like a real user would.
"""

# ================== 工具函数 ==================
def safe_parse_json(content: str):
    if not content or not content.strip():
        raise ValueError("Empty LLM output")

    content = content.strip()

    # 处理代码块格式：```json ... ``` 或 ``` ... ```
    if content.startswith("```"):
        # 移除开头的 ```json 或 ```
        lines = content.split("\n")
        if lines[0].startswith("```"):
            lines = lines[1:]
        # 移除结尾的 ```
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        content = "\n".join(lines).strip()

    # 提取 JSON 对象
    if "{" in content and "}" in content:
        start_idx = content.find("{")
        end_idx = content.rfind("}") + 1
        content = content[start_idx:end_idx]

    return json.loads(content)


def call_llm(task):
    try:
        resp = llm_client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": task},
            ],
            temperature=0,
        )
    except Exception as e:
        raise Exception(f"LLM 请求失败: {e}") from e

    if not resp.choices:
        raise Exception("API响应中'choices'数组为空")

    msg = resp.choices[0].message
    if not msg or not getattr(msg, "content", None):
        raise Exception("API响应格式错误，缺少'message.content'字段")

    content = msg.content
    print("\n[LLM OUTPUT]")
    print(content)

    return safe_parse_json(content)


def log_action(action, detail):
    log = {
        "time": datetime.utcnow().isoformat(),
        "action": action,
        "detail": detail
    }
    print("[LOG]", json.dumps(log, ensure_ascii=False, indent=2))


# ================== Mastodon 行为 ==================
def browse_home():
    """浏览首页时间线"""
    try:
        print(f"🌐 正在访问 Mastodon API: {MASTODON_BASE_URL}/api/v1/timelines/home")
        statuses = mastodon.timeline_home(limit=10)
        print(f"✅ 成功获取 {len(statuses)} 条帖子")
    except Exception as e:
        print(f"⚠️ 首页时间线获取失败: {e}，尝试公共时间线...")
        # 如果首页为空，尝试公共时间线
        endpoint = f"{MASTODON_BASE_URL}/api/v1/timelines/public"
        print(f"🌐 正在访问 Mastodon API: {endpoint}")
        
        start_time = time.time()
        statuses = mastodon.timeline_public(limit=10)
        response_time = time.time() - start_time
        
        if traffic_analyzer:
            traffic_analyzer.log_api_call("GET", "/api/v1/timelines/public", 200, response_time)
        
        print(f"✅ 成功获取 {len(statuses)} 条帖子")
    
    status_info = []
    for s in statuses:
        content_text = s["content"]
        if "<" in content_text:
            content_text = re.sub(r'<[^>]+>', '', content_text)
        
        status_info.append({
            "id": s["id"],
            "account": s["account"]["username"],
            "content_preview": content_text[:50] + "..." if len(content_text) > 50 else content_text
        })
    
    log_action("browse", {
        "count": len(statuses),
        "statuses": status_info
    })
    
    return statuses


def browse_public():
    """浏览公共时间线"""
    print(f"🌐 正在访问 Mastodon API: {MASTODON_BASE_URL}/api/v1/timelines/public")
    statuses = mastodon.timeline_public(limit=10)
    print(f"✅ 成功获取 {len(statuses)} 条帖子")
    status_info = []
    for s in statuses:
        content_text = s["content"]
        if "<" in content_text:
            content_text = re.sub(r'<[^>]+>', '', content_text)
        
        status_info.append({
            "id": s["id"],
            "account": s["account"]["username"],
            "account_id": s["account"]["id"],
            "content_preview": content_text[:50] + "..." if len(content_text) > 50 else content_text
        })
    
    log_action("browse_public", {
        "count": len(statuses),
        "statuses": status_info
    })
    
    return statuses


def follow(account_id):
    """关注账号"""
    try:
        print(f"🌐 正在访问 Mastodon API: {MASTODON_BASE_URL}/api/v1/accounts/{account_id}")
        account = mastodon.account(account_id)
        print(f"🌐 正在访问 Mastodon API: {MASTODON_BASE_URL}/api/v1/accounts/{account_id}/follow")
        mastodon.account_follow(account_id)
        log_action("follow", {
            "account_id": account_id,
            "username": account["username"],
            "display_name": account["display_name"],
            "followers_count": account["followers_count"]
        })
        print(f"✅ 已关注: @{account['username']} ({account['display_name']})")
    except Exception as e:
        print(f"❌ 关注失败: {e}")
        raise


def like(status_id, status_info=None):
    """点赞状态
    
    Args:
        status_id: 状态ID
        status_info: 可选的状态信息字典（从缓存中获取，避免额外API调用）
    """
    try:
        # 先验证状态是否存在（可选，如果失败不影响操作）
        try:
            test_status = mastodon.status(status_id)
            if not test_status:
                raise ValueError("状态不存在")
        except Exception as e:
            print(f"⚠️ 状态 {status_id} 不存在或无法访问: {e}")
            raise ValueError(f"状态不存在: {status_id}")
        
        # 执行点赞操作
        print(f"🌐 正在访问 Mastodon API: {MASTODON_BASE_URL}/api/v1/statuses/{status_id}/favourite")
        mastodon.status_favourite(status_id)

        # 尝试获取状态信息用于日志（如果缓存中没有）
        account_name = "未知账号"
        content_preview = ""
        
        if status_info:
            # 使用缓存的状态信息
            account_name = status_info.get("account", {}).get("username", "未知账号")
            content = status_info.get("content", "")
            if "<" in content:
                content = re.sub(r'<[^>]+>', '', content)
            content_preview = content[:100] + "..." if len(content) > 100 else content
        else:
            # 尝试从API获取（如果失败也不影响操作）
            try:
                status = mastodon.status(status_id)
                account_name = status["account"]["username"]
                content = status["content"]
                if "<" in content:
                    content = re.sub(r'<[^>]+>', '', content)
                content_preview = content[:100] + "..." if len(content) > 100 else content
            except:
                pass  # 获取信息失败不影响操作
        
        log_action("like", {
            "status_id": status_id,
            "account": account_name,
            "content_preview": content_preview
        })
        print(f"👍 已点赞: @{account_name} 的动态")

    except Exception as e:
        print(f"❌ 点赞失败: {e}")
        raise


def bookmark(status_id, status_info=None):
    """收藏状态
    
    Args:
        status_id: 状态ID
        status_info: 可选的状态信息字典（从缓存中获取，避免额外API调用）
    """
    try:
        # 先验证状态是否存在
        try:
            test_status = mastodon.status(status_id)
            if not test_status:
                raise ValueError("状态不存在")
        except Exception as e:
            print(f"⚠️ 状态 {status_id} 不存在或无法访问: {e}")
            raise ValueError(f"状态不存在: {status_id}")
        
        # 执行收藏操作
        print(f"🌐 正在访问 Mastodon API: {MASTODON_BASE_URL}/api/v1/statuses/{status_id}/bookmark")
        mastodon.status_bookmark(status_id)

        # 尝试获取状态信息用于日志
        account_name = "未知账号"
        content_preview = ""
        
        if status_info:
            account_name = status_info.get("account", {}).get("username", "未知账号")
            content = status_info.get("content", "")
            if "<" in content:
                content = re.sub(r'<[^>]+>', '', content)
            content_preview = content[:100] + "..." if len(content) > 100 else content
        else:
            try:
                status = mastodon.status(status_id)
                account_name = status["account"]["username"]
                content = status["content"]
                if "<" in content:
                    content = re.sub(r'<[^>]+>', '', content)
                content_preview = content[:100] + "..." if len(content) > 100 else content
            except:
                pass
        
        log_action("bookmark", {
            "status_id": status_id,
            "account": account_name,
            "content_preview": content_preview
        })
        print(f"🔖 已收藏: @{account_name} 的动态")

    except Exception as e:
        print(f"❌ 收藏失败: {e}")
        raise


def comment(status_id, text, status_info=None):
    """评论状态
    
    Args:
        status_id: 状态ID
        text: 评论内容
        status_info: 可选的状态信息字典（从缓存中获取，避免额外API调用）
    """
    try:
        # 先验证状态是否存在
        try:
            test_status = mastodon.status(status_id)
            if not test_status:
                raise ValueError("状态不存在")
        except Exception as e:
            print(f"⚠️ 状态 {status_id} 不存在或无法访问: {e}")
            raise ValueError(f"状态不存在: {status_id}")
        
        # 执行评论操作
        print(f"🌐 正在访问 Mastodon API: {MASTODON_BASE_URL}/api/v1/statuses (POST)")
        mastodon.status_post(
            status=text,
            in_reply_to_id=status_id,
            visibility="public"
        )

        # 尝试获取状态信息用于日志
        account_name = "未知账号"
        content_preview = ""
        
        if status_info:
            account_name = status_info.get("account", {}).get("username", "未知账号")
            content = status_info.get("content", "")
            if "<" in content:
                content = re.sub(r'<[^>]+>', '', content)
            content_preview = content[:100] + "..." if len(content) > 100 else content
        else:
            try:
                status = mastodon.status(status_id)
                account_name = status["account"]["username"]
                content = status["content"]
                if "<" in content:
                    content = re.sub(r'<[^>]+>', '', content)
                content_preview = content[:100] + "..." if len(content) > 100 else content
            except:
                pass
        
        log_action("comment", {
            "status_id": status_id,
            "reply_to_account": account_name,
            "comment_text": text,
            "original_preview": content_preview
        })
        print(f"💬 已评论: @{account_name} 的动态")
        print(f"   评论内容: {text}")

    except Exception as e:
        print(f"❌ 评论失败: {e}")
        raise


# ================== 转发和发帖功能 ==================
def reblog(status_id, status_info=None):
    """转发状态"""
    try:
        # 先验证状态是否存在
        try:
            test_status = mastodon.status(status_id)
            if not test_status:
                raise ValueError("状态不存在")
        except Exception as e:
            print(f"⚠️ 状态 {status_id} 不存在或无法访问: {e}")
            raise ValueError(f"状态不存在: {status_id}")
        
        print(f"🌐 正在访问 Mastodon API: {MASTODON_BASE_URL}/api/v1/statuses/{status_id}/reblog")
        mastodon.status_reblog(status_id)
        
        # 尝试获取状态信息用于日志
        account_name = "未知账号"
        content_preview = ""
        
        if status_info:
            account_name = status_info.get("account", {}).get("username", "未知账号")
            content = status_info.get("content", "")
            if "<" in content:
                content = re.sub(r'<[^>]+>', '', content)
            content_preview = content[:100] + "..." if len(content) > 100 else content
        else:
            try:
                status = mastodon.status(status_id)
                account_name = status["account"]["username"]
                content = status["content"]
                if "<" in content:
                    content = re.sub(r'<[^>]+>', '', content)
                content_preview = content[:100] + "..." if len(content) > 100 else content
            except:
                pass
        
        log_action("reblog", {
            "status_id": status_id,
            "account": account_name,
            "content_preview": content_preview
        })
        print(f"🔄 已转发: @{account_name} 的动态")
        
    except Exception as e:
        print(f"❌ 转发失败: {e}")
        raise


def post(text):
    """发布新帖子"""
    try:
        print(f"🌐 正在访问 Mastodon API: {MASTODON_BASE_URL}/api/v1/statuses (POST)")
        result = mastodon.status_post(
            status=text,
            visibility="public"
        )
        
        # 处理created_at字段，如果是datetime对象则转换为字符串
        created_at = result.get("created_at", "")
        if isinstance(created_at, datetime):
            created_at = created_at.isoformat()
        elif created_at and not isinstance(created_at, str):
            created_at = str(created_at)
        
        log_action("post", {
            "status_id": result["id"],
            "text": text,
            "created_at": created_at
        })
        print(f"📝 已发布新帖子")
        print(f"   内容: {text[:100]}{'...' if len(text) > 100 else ''}")
        
        return result
        
    except Exception as e:
        print(f"❌ 发帖失败: {e}")
        raise


# ================== Agent 主循环 ==================
def run_agent(steps=30):
    """运行 Agent - 模拟养号行为
    
    Args:
        steps: 运行步数（默认30个行为）
    """
    print(f"🚀 开始模拟养号行为，将执行 {steps} 个动作\n")
    
    statuses_cache = []
    action_history = []  # 记录动作历史
    all_actions_log = []  # 记录所有行为的详细日志
    posted_contents = []  # 记录已发布的帖子内容，避免重复

    for step in range(steps):
        print(f"\n{'='*50}")
        print(f"=== STEP {step+1}/{steps} ===")
        print(f"{'='*50}")

        # 如果没有缓存的状态，先浏览
        if not statuses_cache:
            print("📖 浏览时间线获取内容...")
            statuses_cache = browse_home()

            # 如果首页为空，尝试公共时间线
            if not statuses_cache:
                print("📖 首页为空，浏览公共时间线...")
                statuses_cache = browse_public()

        # 构建任务提示，提供更多上下文
        if statuses_cache:
            statuses_info = []
            for s in statuses_cache[:8]:  # 显示更多状态供选择
                # 清理 HTML 标签，只保留文本内容
                content_text = s["content"]
                if "<" in content_text:
                    content_text = re.sub(r'<[^>]+>', '', content_text)

                statuses_info.append({
                    "id": s["id"],
                    "account_id": s["account"]["id"],
                    "username": s["account"]["username"],
                    "display_name": s["account"].get("display_name", ""),
                    "content": content_text[:150] + "..." if len(content_text) > 150 else content_text
                })

            # 统计所有历史动作的分布
            total_actions = len(action_history)
            action_counts = {}
            for a in action_history:
                action_counts[a] = action_counts.get(a, 0) + 1
            
            # 计算每个动作的百分比
            action_percentages = {}
            for action in ["browse", "like", "reblog", "comment", "bookmark", "post"]:
                count = action_counts.get(action, 0)
                percentage = (count / total_actions * 100) if total_actions > 0 else 0
                action_percentages[action] = percentage
            
            # 目标分布
            target_distribution = {
                "browse": 30,
                "like": 25,
                "reblog": 15,
                "comment": 10,
                "bookmark": 10,
                "post": 10
            }
            
            # 找出使用过少的动作（低于目标50%的）
            underused_actions = []
            for action, target_pct in target_distribution.items():
                current_pct = action_percentages.get(action, 0)
                if current_pct < target_pct * 0.5:  # 如果当前比例低于目标的一半
                    underused_actions.append(action)
            
            # 找出使用过多的动作（超过目标150%的）
            overused_actions = []
            for action, target_pct in target_distribution.items():
                current_pct = action_percentages.get(action, 0)
                if current_pct > target_pct * 1.5:  # 如果当前比例超过目标的1.5倍
                    overused_actions.append(action)
            
            # 生成动作建议
            action_suggestion = ""
            if total_actions > 0:
                suggestion_parts = []
                
                if underused_actions:
                    suggestion_parts.append(f"⚠️ 以下动作使用过少，建议优先选择：{', '.join(underused_actions)}")
                
                if overused_actions:
                    suggestion_parts.append(f"⚠️ 以下动作使用过多，建议减少：{', '.join(overused_actions)}")
                
                if suggestion_parts:
                    action_suggestion = "\n" + "\n".join(suggestion_parts)
                
                # 显示当前分布
                dist_str = ", ".join([f"{k}:{v:.1f}%" for k, v in sorted(action_percentages.items(), key=lambda x: x[1], reverse=True)])
                action_suggestion += f"\n📊 当前行为分布: {dist_str}"

            # 显示已发布的帖子内容（避免重复）
            posted_warning = ""
            if posted_contents:
                posted_warning = f"\n⚠️ 重要：已发布的帖子内容（不要重复）：\n"
                for i, content in enumerate(posted_contents[-5:], 1):  # 只显示最近5条
                    posted_warning += f"  {i}. {content[:50]}{'...' if len(content) > 50 else ''}\n"
                posted_warning += "请确保新帖子内容与以上完全不同！\n"
            
            task = f"""
当前可用的状态列表（共 {len(statuses_cache)} 条）：
{json.dumps(statuses_info, ensure_ascii=False, indent=2)}

已执行 {total_actions} 个动作
{action_suggestion}
{posted_warning}

请选择一个动作（重要：必须保持行为多样性，严格按照目标分布选择）：

目标分布（必须尽量接近）：
- **browse** (30%) - 浏览新内容，用户最常做的动作
- **like** (25%) - 点赞有趣的内容
- **reblog** (15%) - 转发/分享内容
- **comment** (10%) - 评论内容（10-50字）
- **bookmark** (10%) - 收藏值得保存的内容
- **post** (10%) - 发布新帖子（20-200字）

选择规则（严格按照当前分布和目标分布）：
1. 如果某个动作使用过少（低于目标50%），优先选择该动作
2. 如果某个动作使用过多（超过目标150%），避免选择该动作
3. 尽量让最终分布接近目标分布：browse(30%) > like(25%) > reblog(15%) > comment/bookmark/post(各10%)

示例：
- 评论示例："很有意思！"、"学到了"、"感谢分享"、"Interesting!"、"这个观点很棒"
- 发帖示例（必须多样化，不要重复，每次都要不同）：
  * 生活类："今天天气真好，适合出去走走！"、"周末在家看了一部好电影"、"今天尝试了新菜谱，味道不错"、"早上跑步时看到一只可爱的小猫"
  * 思考类："最近在思考一个问题..."、"分享一个有趣的观点"、"大家觉得这个想法怎么样？"、"关于XX的一些思考"
  * 问题类："大家有什么好书推荐吗？"、"想学一门新技能，有什么建议？"、"最近有什么有趣的事情发生吗？"、"有人用过XX工具吗？"
  * 分享类："刚刚看到这个，觉得很有意思"、"分享一个有趣的发现"、"推荐一个不错的网站/工具"、"发现了一个很棒的资源"
  * 心情类："今天心情不错"、"有点累了，需要休息一下"、"充满动力的一天！"、"今天完成了一个小目标"
  * 技术类："今天学了一个新的编程技巧"、"分享一个有用的工具"、"有人遇到过这个问题吗？"
  * 日常类："今天的午餐很美味"、"晚上准备看部电影"、"周末计划去爬山"
  
重要：如果选择post动作，必须生成与已发布内容完全不同的新帖子！不要重复任何之前发过的内容！

必须返回有效的 JSON，不能返回空对象 {{}}。
"""
        else:
            task = """
当前没有可用内容，请选择 browse 来获取新内容。
必须返回有效的 JSON，不能返回空对象 {}。
"""

        try:
            decision = call_llm(task)

            # 检查是否为空对象
            if not decision or decision == {}:
                print("⚠️ LLM 返回空对象，使用默认动作：浏览")
                statuses_cache = browse_home()
                if not statuses_cache:
                    statuses_cache = browse_public()
                # 拟人化延迟
                time.sleep(random.uniform(3, 8))
                continue

        except Exception as e:
            print(f"❌ Agent 解析失败: {e}")
            print("⚠️ 使用默认动作：浏览")
            statuses_cache = browse_home()
            if not statuses_cache:
                statuses_cache = browse_public()
            time.sleep(2)
            continue

        action = decision.get("action")

        if not action:
            print("⚠️ 未找到 action 字段，跳过此步骤")
            continue

        try:
            if action == "browse":
                print("📖 执行浏览动作...")
                statuses_cache = browse_home()
                if not statuses_cache:
                    statuses_cache = browse_public()
                action_history.append("browse")

            elif action == "like":
                status_id = decision.get("status_id")
                if status_id:
                    # 从缓存中查找状态信息
                    status_info = None
                    for s in statuses_cache:
                        if str(s["id"]) == str(status_id):
                            status_info = s
                            break

                    print(f"👍 执行点赞动作，状态ID: {status_id}")
                    try:
                        like(status_id, status_info)
                        action_history.append("like")
                        # 从缓存中移除已处理的状态
                        statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(status_id)]
                    except ValueError as e:
                        # 状态不存在，从缓存中移除并尝试选择其他状态
                        print(f"⚠️ 状态不存在，从缓存中移除：{e}")
                        statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(status_id)]
                        
                        # 如果还有可用状态，自动选择一个进行点赞
                        if statuses_cache:
                            # 随机选择一个可用状态
                            fallback_status = random.choice(statuses_cache)
                            fallback_id = fallback_status["id"]
                            print(f"🔄 自动选择其他状态进行点赞：{fallback_id}")
                            try:
                                like(fallback_id, fallback_status)
                                action_history.append("like")
                                statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(fallback_id)]
                            except Exception as e2:
                                print(f"⚠️ 自动选择的状态也失败：{e2}")
                                statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(fallback_id)]
                                continue
                        else:
                            print("⚠️ 没有其他可用状态，跳过点赞")
                            continue
                    except Exception as e:
                        # 其他类型的错误
                        print(f"❌ 点赞失败：{e}")
                        statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(status_id)]
                        continue
                else:
                    print("⚠️ like 动作缺少 status_id")
                    # 如果没有status_id，自动选择一个状态
                    if statuses_cache:
                        auto_status = random.choice(statuses_cache)
                        auto_id = auto_status["id"]
                        print(f"🔄 自动选择状态进行点赞：{auto_id}")
                        try:
                            like(auto_id, auto_status)
                            action_history.append("like")
                            statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(auto_id)]
                        except Exception as e:
                            print(f"⚠️ 自动选择的状态失败：{e}")
                            statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(auto_id)]
                            continue
                    else:
                        print("⚠️ 没有可用状态，跳过点赞")
                        continue

            elif action == "bookmark":
                status_id = decision.get("status_id")
                if status_id:
                    # 从缓存中查找状态信息
                    status_info = None
                    for s in statuses_cache:
                        if str(s["id"]) == str(status_id):
                            status_info = s
                            break

                    print(f"🔖 执行收藏动作，状态ID: {status_id}")
                    try:
                        bookmark(status_id, status_info)
                        action_history.append("bookmark")
                        statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(status_id)]
                    except ValueError as e:
                        # 状态不存在，从缓存中移除并尝试选择其他状态
                        print(f"⚠️ 状态不存在，从缓存中移除：{e}")
                        statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(status_id)]
                        
                        # 如果还有可用状态，自动选择一个进行收藏
                        if statuses_cache:
                            fallback_status = random.choice(statuses_cache)
                            fallback_id = fallback_status["id"]
                            print(f"🔄 自动选择其他状态进行收藏：{fallback_id}")
                            try:
                                bookmark(fallback_id, fallback_status)
                                action_history.append("bookmark")
                                statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(fallback_id)]
                            except Exception as e2:
                                print(f"⚠️ 自动选择的状态也失败：{e2}")
                                statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(fallback_id)]
                                continue
                        else:
                            print("⚠️ 没有其他可用状态，跳过收藏")
                            continue
                    except Exception as e:
                        print(f"❌ 收藏失败：{e}")
                        statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(status_id)]
                        continue
                else:
                    print("⚠️ bookmark 动作缺少 status_id")
                    # 如果没有status_id，自动选择一个状态
                    if statuses_cache:
                        auto_status = random.choice(statuses_cache)
                        auto_id = auto_status["id"]
                        print(f"🔄 自动选择状态进行收藏：{auto_id}")
                        try:
                            bookmark(auto_id, auto_status)
                            action_history.append("bookmark")
                            statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(auto_id)]
                        except Exception as e:
                            print(f"⚠️ 自动选择的状态失败：{e}")
                            statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(auto_id)]
                            continue
                    else:
                        print("⚠️ 没有可用状态，跳过收藏")
                        continue

            elif action == "comment":
                status_id = decision.get("status_id")
                text = decision.get("text")
                if status_id and text:
                    # 从缓存中查找状态信息
                    status_info = None
                    for s in statuses_cache:
                        if str(s["id"]) == str(status_id):
                            status_info = s
                            break

                    print(f"💬 执行评论动作，状态ID: {status_id}")
                    try:
                        comment(status_id, text, status_info)
                        action_history.append("comment")
                        statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(status_id)]
                    except ValueError as e:
                        # 状态不存在，从缓存中移除并尝试选择其他状态
                        print(f"⚠️ 状态不存在，从缓存中移除：{e}")
                        statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(status_id)]
                        
                        # 如果还有可用状态，自动选择一个进行评论
                        if statuses_cache:
                            fallback_status = random.choice(statuses_cache)
                            fallback_id = fallback_status["id"]
                            print(f"🔄 自动选择其他状态进行评论：{fallback_id}")
                            try:
                                comment(fallback_id, text, fallback_status)
                                action_history.append("comment")
                                statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(fallback_id)]
                            except Exception as e2:
                                print(f"⚠️ 自动选择的状态也失败：{e2}")
                                statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(fallback_id)]
                                continue
                        else:
                            print("⚠️ 没有其他可用状态，跳过评论")
                            continue
                    except Exception as e:
                        print(f"❌ 评论失败：{e}")
                        statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(status_id)]
                        continue
                else:
                    print("⚠️ comment 动作缺少 status_id 或 text")
                    if not text:
                        print("   提示：comment 必须包含 text 字段，例如：{\"action\":\"comment\",\"status_id\":123,\"text\":\"很有意思！\"}")
                    if not status_id and statuses_cache:
                        # 如果有text但没有status_id，自动选择一个状态
                        auto_status = random.choice(statuses_cache)
                        auto_id = auto_status["id"]
                        print(f"🔄 自动选择状态进行评论：{auto_id}")
                        try:
                            comment(auto_id, text, auto_status)
                            action_history.append("comment")
                            statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(auto_id)]
                        except Exception as e:
                            print(f"⚠️ 自动选择的状态失败：{e}")
                            statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(auto_id)]
                            continue
                    continue

            elif action == "reblog":
                status_id = decision.get("status_id")
                if status_id:
                    # 从缓存中查找状态信息
                    status_info = None
                    for s in statuses_cache:
                        if str(s["id"]) == str(status_id):
                            status_info = s
                            break
                    
                    print(f"🔄 执行转发动作，状态ID: {status_id}")
                    try:
                        reblog(status_id, status_info)
                        action_history.append("reblog")
                        statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(status_id)]
                    except ValueError as e:
                        # 状态不存在，从缓存中移除并尝试选择其他状态
                        print(f"⚠️ 状态不存在，从缓存中移除：{e}")
                        statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(status_id)]
                        
                        # 如果还有可用状态，自动选择一个进行转发
                        if statuses_cache:
                            fallback_status = random.choice(statuses_cache)
                            fallback_id = fallback_status["id"]
                            print(f"🔄 自动选择其他状态进行转发：{fallback_id}")
                            try:
                                reblog(fallback_id, fallback_status)
                                action_history.append("reblog")
                                statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(fallback_id)]
                            except Exception as e2:
                                print(f"⚠️ 自动选择的状态也失败：{e2}")
                                statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(fallback_id)]
                                continue
                        else:
                            print("⚠️ 没有其他可用状态，跳过转发")
                            continue
                    except Exception as e:
                        print(f"❌ 转发失败：{e}")
                        statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(status_id)]
                        continue
                else:
                    print("⚠️ reblog 动作缺少 status_id")
                    # 如果没有status_id，自动选择一个状态
                    if statuses_cache:
                        auto_status = random.choice(statuses_cache)
                        auto_id = auto_status["id"]
                        print(f"🔄 自动选择状态进行转发：{auto_id}")
                        try:
                            reblog(auto_id, auto_status)
                            action_history.append("reblog")
                            statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(auto_id)]
                        except Exception as e:
                            print(f"⚠️ 自动选择的状态失败：{e}")
                            statuses_cache = [s for s in statuses_cache if str(s["id"]) != str(auto_id)]
                            continue
                    else:
                        print("⚠️ 没有可用状态，跳过转发")
                        continue

            elif action == "post":
                text = decision.get("text")
                if text:
                    # 检查是否重复
                    if text in posted_contents:
                        print(f"⚠️ 检测到重复帖子内容，跳过发帖")
                        print(f"   重复内容: {text[:50]}...")
                        continue
                    
                    print(f"📝 执行发帖动作")
                    try:
                        post(text)
                        action_history.append("post")
                        posted_contents.append(text)  # 记录已发布的帖子
                        # 发帖后等待一下，然后浏览获取新内容（拟人化延迟）
                        time.sleep(random.uniform(3, 8))
                        statuses_cache = browse_home()
                        if not statuses_cache:
                            statuses_cache = browse_public()
                    except Exception as e:
                        print(f"❌ 发帖失败: {e}")
                        # 发帖失败不影响继续执行
                        continue
                else:
                    print("⚠️ post 动作缺少 text")
                    continue

            else:
                print(f"⚠️ 未知动作: {action}")
                print(f"   完整决策: {decision}")
                continue

            # 记录行为到日志
            action_log = {
                "step": step + 1,
                "action": action,
                "time": datetime.utcnow().isoformat(),
                "decision": decision
            }
            all_actions_log.append(action_log)

            # 显示动作统计
            if len(action_history) > 0:
                print(f"\n📊 动作统计（最近10次）: {', '.join(action_history[-10:])}")
                # 显示总体统计
                action_counts = {}
                for a in action_history:
                    action_counts[a] = action_counts.get(a, 0) + 1
                print(f"📈 总体统计: {json.dumps(action_counts, ensure_ascii=False)}")

        except Exception as e:
            print(f"❌ 动作执行失败: {e}")
            import traceback
            traceback.print_exc()

        # 拟人化延迟：模拟真实用户的思考时间
        # 30%快速操作（0.5-2秒），50%正常浏览（3-8秒），20%思考时间（10-30秒）
        delay_choice = random.random()
        if delay_choice < 0.3:
            wait_time = random.uniform(0.5, 2.0)
        elif delay_choice < 0.8:
            wait_time = random.uniform(3, 8)
        else:
            wait_time = random.uniform(10, 30)
        
        print(f"\n⏳ 等待 {wait_time:.1f} 秒后继续...")
        time.sleep(wait_time)
    
    # 输出所有行为记录
    print("\n" + "=" * 50)
    print("📋 所有行为记录汇总")
    print("=" * 50)
    for log in all_actions_log:
        print(f"[{log['step']:2d}] {log['time']} - {log['action']}: {json.dumps(log['decision'], ensure_ascii=False)}")
    
    # 输出最终统计
    print("\n" + "=" * 50)
    print("📊 最终行为统计")
    print("=" * 50)
    final_counts = {}
    for a in action_history:
        final_counts[a] = final_counts.get(a, 0) + 1
    for action, count in sorted(final_counts.items(), key=lambda x: x[1], reverse=True):
        percentage = (count / len(action_history)) * 100 if action_history else 0
        print(f"  {action:10s}: {count:3d} 次 ({percentage:5.1f}%)")
    print(f"\n总计执行了 {len(action_history)} 个行为")


# ================== 启动 ==================
if __name__ == "__main__":
    print("🚀 启动 Mastodon Agent（LLM: AIHubMix / deepseek-v4-pro）- 模拟养号行为")
    print("=" * 50)
    run_agent(steps=30)
    print("\n" + "=" * 50)
    print("✅ Agent 运行完成")
