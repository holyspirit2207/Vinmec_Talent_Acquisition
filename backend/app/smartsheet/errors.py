"""Secret-safe connector error taxonomy."""

from __future__ import annotations

from app.contracts import ConnectorError, ErrorInfo


MESSAGES = {
    "write_blocked": "Thao tác ghi bị chặn vì kết nối này chỉ cho phép đọc.",
    "unsupported_region": "Khu vực Smartsheet không được hỗ trợ.",
    "auth_invalid": "Mã xác thực Smartsheet không hợp lệ.",
    "forbidden": "Không có quyền đọc tài nguyên Smartsheet này.",
    "not_found": "Không tìm thấy tài nguyên Smartsheet được yêu cầu.",
    "rate_limited": "Smartsheet đang giới hạn tần suất yêu cầu; vui lòng thử lại.",
    "timeout": "Smartsheet không phản hồi kịp thời sau khi thử lại.",
    "network": "Không thể kết nối đến Smartsheet sau khi thử lại.",
    "server_error": "Máy chủ Smartsheet gặp lỗi sau khi thử lại.",
    "invalid_response": "Phản hồi Smartsheet không đúng định dạng mong đợi.",
    "pagination_inconsistent": "Dữ liệu phân trang không nhất quán; kết quả có thể chưa đầy đủ.",
}


def info(code: str, *, status: int | None = None, retryable: bool = False,
         context: dict[str, str] | None = None) -> ErrorInfo:
    return ErrorInfo(code=code, message=MESSAGES[code], http_status=status,
                     retryable=retryable, context=context or {})


def failure(code: str, **kwargs: object) -> ConnectorError:
    return ConnectorError(info(code, **kwargs))
