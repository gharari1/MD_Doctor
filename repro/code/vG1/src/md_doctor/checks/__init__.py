"""The check library. D1 runs every check in FIXED_CHECKS, in this order, on every round.

The order is from cause to effect: what the script sets, what the log reports, then what the outputs and the
analysis show. When several checks fail, the fault family D1 reports is that of the first one in this order.
"""
from .base import ABSTAIN, FAIL, PASS, Check, CheckResult, Material, Series
from .log_health import AtomCountCheck, EnergyConservationCheck, LogWarningsCheck, MotionCheck, NeighborListCheck
from .outputs_checks import AnalysisRunsCheck, DataUseCheck, EquilibrationCheck, ExtractionCheck, SamplingCheck
from .sample import PhaseCheck, ThermostatDynamicsCheck
from .statement import (CouplingTimesCheck, ElementMapCheck, EnsembleCheck, ForceFieldCheck, MassCheck, PressureCheck,
                        RunLengthCheck, StateDensityCheck, StructureCheck, SystemSizeCheck, TimestepCheck)
from .temperature import TemperatureCheck

FIXED_CHECKS = (
    # statement against script
    SystemSizeCheck(), StructureCheck(), StateDensityCheck(), ForceFieldCheck(), ElementMapCheck(), MassCheck(),
    TimestepCheck(), CouplingTimesCheck(), RunLengthCheck(), EnsembleCheck(), PressureCheck(), TemperatureCheck(),
    ThermostatDynamicsCheck(),
    # log health
    LogWarningsCheck(), AtomCountCheck(), MotionCheck(), NeighborListCheck(), EnergyConservationCheck(),
    # outputs and analysis
    AnalysisRunsCheck(), PhaseCheck(), EquilibrationCheck(), SamplingCheck(), DataUseCheck(), ExtractionCheck(),
)

__all__ = ["ABSTAIN", "FAIL", "PASS", "Check", "CheckResult", "Material", "Series", "FIXED_CHECKS", "TemperatureCheck"]
