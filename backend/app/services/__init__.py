"""领域服务注册表：通用资源路由按模块 key 分派到独立业务服务。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.daily_log import DailyLogService
from app.services.material_in import MaterialInService
from app.services.equipment import EquipmentService
from app.services.inspection import InspectionService
from app.services.safety import SafetyService
from app.services.worker import WorkerService
from app.services.concrete import ConcreteService
from app.services.rebar import RebarService
from app.services.formwork import FormworkService
from app.services.test_report import TestReportService
from app.services.change_order import ChangeOrderService
from app.services.weather_log import WeatherLogService
from app.services.material_out import MaterialOutService
from app.services.milestone import MilestoneService
from app.services.photo_log import PhotoLogService
from app.services.subcontractor import SubcontractorService
from app.services.tooling import ToolingService
from app.services.water_stop import WaterStopService
from app.services.rectify import RectifyService
from app.services.completion import CompletionService
from app.services.tooling_ledger import ToolingLedgerService
from app.services.tooling_settlement import ToolingSettlementService
from app.services.subcontractor_todo import SubcontractorTodoService

SERVICES: dict[str, BaseModuleService] = {
    "daily_log": DailyLogService(),
    "material_in": MaterialInService(),
    "equipment": EquipmentService(),
    "inspection": InspectionService(),
    "safety": SafetyService(),
    "worker": WorkerService(),
    "concrete": ConcreteService(),
    "rebar": RebarService(),
    "formwork": FormworkService(),
    "test_report": TestReportService(),
    "change_order": ChangeOrderService(),
    "weather_log": WeatherLogService(),
    "material_out": MaterialOutService(),
    "milestone": MilestoneService(),
    "photo_log": PhotoLogService(),
    "subcontractor": SubcontractorService(),
    "tooling": ToolingService(),
    "water_stop": WaterStopService(),
    "rectify": RectifyService(),
    "completion": CompletionService(),
    "tooling_ledger": ToolingLedgerService(),
    "tooling_settlement": ToolingSettlementService(),
    "subcontractor_todo": SubcontractorTodoService(),
}


def service_for(module: str) -> BaseModuleService | None:
    return SERVICES.get(module)
