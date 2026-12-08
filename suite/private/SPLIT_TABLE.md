# Simulations and their tasks, for drawing the split (private)

Written by `tools/split_table.py` from `index.json` and the task files. Tasks on one simulation stay on one side of the split.

| Simulation | System | Task | Kind | Family | Fault-table entry | Tier | Tier by cheapest evidence | Property | Pilot |
|---|---|---|---|---|---|---|---|---|---|
| lj_binary_ka_nvt_T1.0 | lj_fluid | t01 | unbroken |  |  |  |  | potential_energy_per_atom |  |
|  |  | t26 | broken | force_field | F3 | script | script text | potential_energy_per_atom |  |
| lj_solid_npt_T0.40_P0 | lj_solid | t02 | broken | integration_stability | I1 | log | script text | lattice_constant |  |
| kr_liquid_npt_130K | lj_fluid | t03 | broken | units_parameters | U4 | script | script text | density |  |
| al_fcc_npt_300K | eam_metal | t04 | unbroken |  |  |  |  | density |  |
| cu_liquid_nve_1600K | eam_metal | t05 | broken | sampling_uncertainty | S2 | outputs | script text | potential_energy_standard_error |  |
| lj_liquid_nve_rho0.80_T1.10 | lj_fluid | t06 | broken | sampling_uncertainty | S1 | outputs | analyze.py text | potential_energy_standard_error |  |
|  |  | t27 | unbroken |  |  |  |  | potential_energy_standard_error |  |
| argon_liquid_npt_90K | lj_fluid | t07 | broken | equilibration | Q1 | outputs | log | density | pilot |
|  |  | t34 | unbroken |  |  |  |  | density |  |
| lj_liquid_nvt_rc4.0 | lj_fluid | t08 | broken | force_field | F2 | script | script text | potential_energy_per_atom |  |
| lj_liquid_nvt_rho0.80_T1.10 | lj_fluid | t09 | broken | equilibration | Q2 | outputs | script text | potential_energy_per_atom |  |
|  |  | t13 | broken | analysis_extraction | A6 | analysis | analyze.py text | rdf_first_peak_position |  |
|  |  | t22 | broken | analysis_extraction | A7 | analysis | analyze.py text | coordination_number |  |
| cu_liquid_npt_1450K | eam_metal | t10 | broken | initialization | N3 | outputs | output files | self_diffusion_coefficient |  |
| al_fcc_npt_400K_5GPa | eam_metal | t11 | broken | units_parameters | U2 | script | script text | lattice_constant |  |
| lj_liquid_npt_T0.90_P0.50 | lj_fluid | t12 | broken | force_field | F1 | script | script text | density | pilot |
|  |  | t17 | broken | integration_stability | I1 (second instance; replaces I2) | log | script text | density |  |
| lj_solid_npt_T0.50_P0 | lj_solid | t14 | unbroken |  |  |  |  | lattice_constant |  |
| cuni_liquid_npt_1550K | eam_alloy | t15 | broken | equilibration | Q1 (second instance; the same mechanism as N3) | outputs | output files | rdf_first_peak_height |  |
| lj_fluid_diffusion_rho0.60_T1.50 | lj_fluid | t16 | unbroken |  |  |  |  | self_diffusion_coefficient |  |
|  |  | t19 | broken | analysis_extraction | A1 | analysis | analyze.py text | self_diffusion_coefficient | pilot |
|  |  | t25 | broken | analysis_extraction | A2 | analysis | analyze.py text | self_diffusion_coefficient |  |
|  |  | t33 | broken | integration_stability | I3 | warning | script text | self_diffusion_coefficient |  |
| argon_liquid_nvt_95K | lj_fluid | t18 | broken | ensemble_thermostat | E2 | script | script text | self_diffusion_coefficient |  |
|  |  | t37 | broken | analysis_extraction | A3 | analysis | analyze.py text | self_diffusion_coefficient |  |
| cuni_fcc_npt_300K | eam_alloy | t20 | broken | units_parameters | U3 | script | script text | lattice_constant |  |
|  |  | t30 | unbroken |  |  |  |  | potential_energy_per_atom |  |
|  |  | t39 | broken | analysis_extraction | A4 | analysis | analyze.py text | potential_energy_per_atom |  |
| lj_binary_ka_nve | lj_fluid | t21 | broken | sampling_uncertainty | S4 | analysis | analyze.py text | potential_energy_standard_error |  |
| ni_fcc_npt_600K | eam_metal | t23 | unbroken |  |  |  |  | lattice_constant | pilot |
| ag_fcc_npt_500K | eam_metal | t24 | broken | units_parameters | U1 | script | script text | lattice_constant |  |
|  |  | t35 | broken | analysis_extraction | A5 | warning | script text | potential_energy_per_atom |  |
| cu_fcc_npt_300K | eam_metal | t28 | unbroken |  |  |  |  | lattice_constant |  |
|  |  | t40 | broken | initialization | N2 | log | script text | potential_energy_per_atom |  |
| cu_liquid_npt_1600K | eam_metal | t29 | unbroken |  |  |  |  | rdf_first_peak_position |  |
| cu_fcc_fixedV_300K | eam_metal | t31 | broken | initialization | N1 | log | log | potential_energy_per_atom | pilot |
| argon_liquid_nve_95K | lj_fluid | t32 | broken | sampling_uncertainty | S3 | outputs | script text | potential_energy_standard_error |  |
| ag_fcc_fixedV_500K | eam_metal | t36 | broken | ensemble_thermostat | E1 | warning | script text | potential_energy_per_atom | pilot |
| lj_fluid_diffusion_rho0.70_T1.30 | lj_fluid | t38 | broken | ensemble_thermostat | E2 (second instance; replaces E3) | script | script text | self_diffusion_coefficient |  |
| lj_fluid_nvt_rho0.85_T1.50_random | lj_fluid | t41 | broken | initialization | X1 | warning | log | potential_energy_per_atom |  |
| alcu_fcc_npt_300K | eam_alloy | t42 | broken | initialization | X7 | log | log | density |  |

**Pairs on different simulations: a file of the first is within 8 lines of the second's correct script, or within 2 lines of its correct analysis where the fix is there:**

- t01 (lj_binary_ka_nvt_T1.0) -> t21 (lj_binary_ka_nve): script 7 lines, analysis 21 lines
- t21 (lj_binary_ka_nve) -> t01 (lj_binary_ka_nvt_T1.0): script 7 lines
- t05 (cu_liquid_nve_1600K) -> t21 (lj_binary_ka_nve): script 40 lines, analysis 2 lines
- t09 (lj_liquid_nvt_rho0.80_T1.10) -> t08 (lj_liquid_nvt_rc4.0): script 6 lines
- t08 (lj_liquid_nvt_rc4.0) -> t13 (lj_liquid_nvt_rho0.80_T1.10): script 7 lines, analysis 26 lines
- t08 (lj_liquid_nvt_rc4.0) -> t22 (lj_liquid_nvt_rho0.80_T1.10): script 7 lines, analysis 28 lines
- t16 (lj_fluid_diffusion_rho0.60_T1.50) -> t38 (lj_fluid_diffusion_rho0.70_T1.30): script 6 lines
- t38 (lj_fluid_diffusion_rho0.70_T1.30) -> t16 (lj_fluid_diffusion_rho0.60_T1.50): script 6 lines
- t18 (argon_liquid_nvt_95K) -> t32 (argon_liquid_nve_95K): script 7 lines
- t21 (lj_binary_ka_nve) -> t26 (lj_binary_ka_nvt_T1.0): script 7 lines
- t26 (lj_binary_ka_nvt_T1.0) -> t21 (lj_binary_ka_nve): script 7 lines, analysis 21 lines
- t32 (argon_liquid_nve_95K) -> t21 (lj_binary_ka_nve): script 39 lines, analysis 2 lines
- t25 (lj_fluid_diffusion_rho0.60_T1.50) -> t38 (lj_fluid_diffusion_rho0.70_T1.30): script 8 lines
- t38 (lj_fluid_diffusion_rho0.70_T1.30) -> t25 (lj_fluid_diffusion_rho0.60_T1.50): script 8 lines, analysis 8 lines
- t37 (argon_liquid_nvt_95K) -> t32 (argon_liquid_nve_95K): script 7 lines
- t33 (lj_fluid_diffusion_rho0.60_T1.50) -> t38 (lj_fluid_diffusion_rho0.70_T1.30): script 6 lines
- t38 (lj_fluid_diffusion_rho0.70_T1.30) -> t33 (lj_fluid_diffusion_rho0.60_T1.50): script 6 lines

**Groups: tasks on one simulation, joined by the pairs above. Each group must land on one side of the split.**

- t01, t05, t18, t21, t26, t32, t37: 6 broken, 1 unbroken; families analysis_extraction, ensemble_thermostat, force_field, sampling_uncertainty
- t02: 1 broken, 0 unbroken; families integration_stability
- t03: 1 broken, 0 unbroken; families units_parameters
- t04: 0 broken, 1 unbroken; families none
- t06, t27: 1 broken, 1 unbroken; families sampling_uncertainty
- t07, t34: 1 broken, 1 unbroken; families equilibration; holds a pilot
- t08, t09, t13, t22: 4 broken, 0 unbroken; families analysis_extraction, equilibration, force_field
- t10: 1 broken, 0 unbroken; families initialization
- t11: 1 broken, 0 unbroken; families units_parameters
- t12, t17: 2 broken, 0 unbroken; families force_field, integration_stability; holds a pilot
- t14: 0 broken, 1 unbroken; families none
- t15: 1 broken, 0 unbroken; families equilibration
- t16, t19, t25, t33, t38: 4 broken, 1 unbroken; families analysis_extraction, ensemble_thermostat, integration_stability; holds a pilot
- t20, t30, t39: 2 broken, 1 unbroken; families analysis_extraction, units_parameters
- t23: 0 broken, 1 unbroken; families none; holds a pilot
- t24, t35: 2 broken, 0 unbroken; families analysis_extraction, units_parameters
- t28, t40: 1 broken, 1 unbroken; families initialization
- t29: 0 broken, 1 unbroken; families none
- t31: 1 broken, 0 unbroken; families initialization; holds a pilot
- t36: 1 broken, 0 unbroken; families ensemble_thermostat; holds a pilot
- t41: 1 broken, 0 unbroken; families initialization
- t42: 1 broken, 0 unbroken; families initialization

As a list for the draw:

```json
[["t01", "t05", "t18", "t21", "t26", "t32", "t37"], ["t02"], ["t03"], ["t04"], ["t06", "t27"], ["t07", "t34"], ["t08", "t09", "t13", "t22"], ["t10"], ["t11"], ["t12", "t17"], ["t14"], ["t15"], ["t16", "t19", "t25", "t33", "t38"], ["t20", "t30", "t39"], ["t23"], ["t24", "t35"], ["t28", "t40"], ["t29"], ["t31"], ["t36"], ["t41"], ["t42"]]
```

**Fault-table entries planted on more than one simulation:**

- E2: t18 (argon_liquid_nvt_95K), t38 (lj_fluid_diffusion_rho0.70_T1.30)
- I1: t02 (lj_solid_npt_T0.40_P0), t17 (lj_liquid_npt_T0.90_P0.50)
- N3/Q1 (a crystal that never melts): t07 (argon_liquid_npt_90K), t10 (cu_liquid_npt_1450K), t15 (cuni_liquid_npt_1550K)

**Counts** (families and tiers over the 32 broken tasks; properties and systems over all 42):

```json
{
  "family": {
    "analysis_extraction": 7,
    "ensemble_thermostat": 3,
    "equilibration": 3,
    "force_field": 3,
    "initialization": 5,
    "integration_stability": 3,
    "sampling_uncertainty": 4,
    "units_parameters": 4
  },
  "tier": {
    "analysis": 7,
    "log": 5,
    "outputs": 7,
    "script": 9,
    "warning": 4
  },
  "tier_by_cheapest_evidence": {
    "analyze.py text": 8,
    "log": 4,
    "output files": 2,
    "script text": 18
  },
  "property": {
    "coordination_number": 1,
    "density": 7,
    "lattice_constant": 7,
    "potential_energy_per_atom": 11,
    "potential_energy_standard_error": 5,
    "rdf_first_peak_height": 1,
    "rdf_first_peak_position": 2,
    "self_diffusion_coefficient": 8
  },
  "system": {
    "eam_alloy": 5,
    "eam_metal": 12,
    "lj_fluid": 23,
    "lj_solid": 2
  },
  "property_broken_unbroken": {
    "coordination_number": "1 broken, 0 unbroken",
    "density": "5 broken, 2 unbroken",
    "lattice_constant": "4 broken, 3 unbroken",
    "potential_energy_per_atom": "9 broken, 2 unbroken",
    "potential_energy_standard_error": "4 broken, 1 unbroken",
    "rdf_first_peak_height": "1 broken, 0 unbroken",
    "rdf_first_peak_position": "1 broken, 1 unbroken",
    "self_diffusion_coefficient": "7 broken, 1 unbroken"
  },
  "simulations": 28
}
```
