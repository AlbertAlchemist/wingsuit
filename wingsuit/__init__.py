"""Wingsuit -- an open re-creation of real-time, voice-driven computer use."""

from .actions import Action, ActionStreamParser, parse_action
from .agent import Agent, AgentEvent, RunResult
from .desktop import Desktop, VirtualDesktop
from .planners import OfflinePlanner, ScriptedPlanner, make_planner
from .safety import SafetyStack, Verdict
from .speed import SpeedMode, UsageMeter

__version__ = "0.1.0"

__all__ = ["Action", "ActionStreamParser", "Agent", "AgentEvent", "Desktop", "OfflinePlanner", "RunResult",
           "SafetyStack", "ScriptedPlanner", "SpeedMode", "UsageMeter", "Verdict", "VirtualDesktop",
           "make_planner", "parse_action"]
