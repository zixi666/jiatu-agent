"""应用配置：全部来自环境变量（.env / 系统环境），禁止硬编码密钥。"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # 应用
    app_env: str = "dev"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    # 多实例部署时用于区分进程，健康检查会返回
    instance_id: str = "local"

    # 登录会话：生产环境必须通过环境变量覆盖
    session_secret: str = "dev-only-change-me"
    session_max_age_days: int = 7
    demo_coach_phone: str = "13800000000"

    # Redis：多实例共享登录验证码；留空则退回进程内存（仅单实例）
    redis_url: str = ""

    # LangGraph 会话检查点：多实例指向同一 SQLite 文件；留空则用进程内存
    checkpoint_db: str = ""

    # 对外访问地址：短信回执链接用它拼接
    app_base_url: str = "http://127.0.0.1:8000"

    # 数据库
    database_url: str = "sqlite:///./data/jiantu.db"

    # 大模型
    llm_provider: str = "openai-compatible"
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""

    # 地图
    map_provider: str = "mock"  # mock | amap
    amap_api_key: str = ""
    # Web端(JS API) Key：只用于浏览器地图渲染，与服务端 Web 服务 Key 不同
    amap_js_api_key: str = ""
    # JS API 2.0 安全密钥，按高德控制台要求填写，可为空
    amap_js_security_code: str = ""
    map_cache_ttl_seconds: int = 86400

    # 排课：相邻两节课之间额外预留的通勤缓冲（分钟）
    schedule_commute_buffer_minutes: int = 10

    # 短信通知
    sms_provider: str = "mock"  # mock | aliyun
    # 登录验证码与课程通知共用的重试配置
    sms_max_retries: int = 2
    sms_retry_delay_seconds: float = 0.5
    aliyun_sms_access_key_id: str = ""
    aliyun_sms_access_key_secret: str = ""
    aliyun_sms_sign_name: str = ""
    aliyun_sms_template_code: str = ""

    # 语音
    asr_provider: str = "mock"  # mock | teleai
    tts_provider: str = "mock"  # mock | browser | local
    # 本地中文 TTS（sherpa-onnx VITS / aishell3）
    local_tts_model_dir: str = "/app/models/tts-aishell3"
    local_tts_num_threads: int = 2
    local_tts_speaker_id: int = 0
    local_tts_speed: float = 1.0
    teleai_app_id: str = ""
    teleai_asr_url: str = "https://api-maas.teleai.com.cn/aipaas/voice/v1/asr/short"
    # 第三方 ASR 偶发 403/超时：单次超时短一点、失败重试一次，避免前端干等 50 秒
    teleai_asr_timeout: float = 18.0
    teleai_asr_retries: int = 1
    # 本地 SenseVoice（sherpa-onnx）：CPU 推理，无外部依赖
    local_asr_model_dir: str = "/app/models/sensevoice"
    local_asr_num_threads: int = 2
    local_asr_language: str = "zh"
    mock_asr_text: str = "查一下王芳的信息"

    # 图片理解：mock | openai（复用 LLM 配置）| teleai（星辰多模态）
    vision_provider: str = "mock"
    vision_model: str = ""  # 留空时复用 llm_model；teleai 默认 TeleAI/TeleMM
    mock_ocr_address: str = "北京市朝阳区望京SOHO T1座"
    # mock 模式下返回的内容：address 只返回地址，student 返回完整学员资料
    mock_ocr_mode: str = "address"
    # TeleAI 星辰多模态
    teleai_api_key: str = ""
    teleai_vision_url: str = (
        "https://api-maas.teleai.com.cn/aipaas/mllm/v1/telemm30b/completions"
    )

    # 教练默认配置（种子数据使用）
    coach_name: str = "王教练"
    coach_depart_address: str = "北京市朝阳区望京SOHO"
    coach_depart_lng: float = 116.470293
    coach_depart_lat: float = 39.996171
    coach_daily_max_minutes: int = 480
    coach_work_start: str = "08:00"
    coach_work_end: str = "20:00"


@lru_cache
def get_settings() -> Settings:
    return Settings()
