# Tasks of the suite (private)

Written by `tools/report_table.py` from each task's private files and the validation report.

| Task | Kind | Family | Tier | Cheapest evidence | Property | Underlying simulation | Reference | Tolerance | Rel. | Set by | Given: miss (tol) | Twin, held-out seeds: max (tol) | Variants: max (tol) | Run (s) | Valid |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| t01 | unbroken | none |  |  | potential_energy_per_atom | lj_binary_ka_nvt_T1.0 | -6.58322 epsilon_AA | 0.0211126 | 0.32 % | seed spread | 0.13 | 0.13 | 0.42 | 5.0 | yes |
| t02 | broken | integration_stability | log | script text | lattice_constant | lj_solid_npt_T0.40_P0 | 1.58705 sigma | 0.000317409 | 0.02 % | crystal floor | 3.54 | 0.28 | 0.80 | 9.91 | yes |
| t03 | broken | units_parameters | script | script text | density | kr_liquid_npt_130K | 2.3366 g/cm^3 | 0.0169435 | 0.73 % | seed spread | 26.25 | 0.29 | 0.06 | 3.77 | yes |
| t04 | unbroken | none |  |  | density | al_fcc_npt_300K | 2.7769 g/cm^3 | 0.00087397 | 0.03 % | seed spread | 0.25 | 0.25 | 0.30 | 5.4 | yes |
| t05 | broken | sampling_uncertainty | outputs | script text | potential_energy_standard_error | cu_liquid_nve_1600K | 5.56052e-05 eV | 8.2896e-06 | 14.91 % | seed spread | 4.65 | 0.19 | 0.73 | 16.86 | yes |
| t06 | broken | sampling_uncertainty | outputs | analyze.py text | potential_energy_standard_error | lj_liquid_nve_rho0.80_T1.10 | 0.000238575 epsilon | 4.48629e-05 | 18.80 % | seed spread | 3.93 | 0.18 | 0.19 | 19.64 | yes |
| t07 | broken | equilibration | outputs | log | density | argon_liquid_npt_90K | 1.37962 g/cm^3 | 0.00413689 | 0.30 % | seed spread | 48.87 | 0.48 | 0.19 | 8.32 | yes |
| t08 | broken | force_field | script | script text | potential_energy_per_atom | lj_liquid_nvt_rc4.0 | -5.34263 epsilon | 0.011 | 0.21 % | energy floor | 28.74 | 0.42 | 0.39 | 7.9 | yes |
| t09 | broken | equilibration | outputs | script text | potential_energy_per_atom | lj_liquid_nvt_rho0.80_T1.10 | -5.02492 epsilon | 0.011 | 0.22 % | energy floor | 15.44 | 0.22 | 0.04 | 5.47 | yes |
| t10 | broken | initialization | outputs | output files | self_diffusion_coefficient | cu_liquid_npt_1450K | 0.399199 Angstrom^2/ps | 0.0875221 | 21.92 % | seed spread | 4.56 | 0.20 | 0.12 | 10.53 | yes |
| t11 | broken | units_parameters | script | script text | lattice_constant | al_fcc_npt_400K_5GPa | 3.94809 Angstrom | 0.000789619 | 0.02 % | crystal floor | 90.50 | 0.05 | 0.21 | 8.53 | yes |
| t12 | broken | force_field | script | script text | density | lj_liquid_npt_T0.90_P0.50 | 0.799077 sigma^-3 | 0.00242691 | 0.30 % | seed spread | 23.48 | 0.21 | 0.22 | 6.83 | yes |
| t13 | broken | analysis_extraction | analysis | analyze.py text | rdf_first_peak_position | lj_liquid_nvt_rho0.80_T1.10 | 1.07646 sigma | 0.00356435 | 0.33 % | seed spread | 14933.08 | 0.23 | 0.35 | 4.34 | yes |
| t14 | unbroken | none |  |  | lattice_constant | lj_solid_npt_T0.50_P0 | 1.59942 sigma | 0.000463816 | 0.03 % | seed spread | 0.52 | 0.52 | 0.35 | 4.05 | yes |
| t15 | broken | equilibration | outputs | output files | rdf_first_peak_height | cuni_liquid_npt_1550K | 2.70141 dimensionless | 0.0446425 | 1.65 % | seed spread | 9.45 | 0.33 | 0.46 | 8.18 | yes |
| t16 | unbroken | none |  |  | self_diffusion_coefficient | lj_fluid_diffusion_rho0.60_T1.50 | 0.2307 sigma^2/tau | 0.0567578 | 24.60 % | seed spread | 0.28 | 0.20 | 0.24 | 9.51 | yes |
| t17 | broken | integration_stability | log | script text | density | lj_liquid_npt_T0.90_P0.50 | 0.79897 sigma^-3 | 0.00243491 | 0.30 % | seed spread | 2.45 | 0.13 | 0.06 | 7.1 | yes |
| t18 | broken | ensemble_thermostat | script | script text | self_diffusion_coefficient | argon_liquid_nvt_95K | 2.63348 1e-5 cm^2/s | 0.50194 | 19.06 % | seed spread | 4.47 | 0.29 | 0.19 | 16.47 | yes |
| t19 | broken | analysis_extraction | analysis | analyze.py text | self_diffusion_coefficient | lj_fluid_diffusion_rho0.60_T1.50 | 0.233149 sigma^2/tau | 0.0769822 | 33.02 % | seed spread | 5.05 | 0.24 | 0.23 | 9.75 | yes |
| t20 | broken | units_parameters | script | script text | lattice_constant | cuni_fcc_npt_300K | 3.62115 Angstrom | 0.000875078 | 0.02 % | seed spread | 55.48 | 0.30 | 0.17 | 8.75 | yes |
| t21 | broken | sampling_uncertainty | analysis | analyze.py text | potential_energy_standard_error | lj_binary_ka_nve | 0.000703821 epsilon_AA | 0.000289639 | 41.15 % | seed spread | 19.99 | 0.28 | 0.13 | 13.41 | yes |
| t22 | broken | analysis_extraction | analysis | analyze.py text | coordination_number | lj_liquid_nvt_rho0.80_T1.10 | 11.269 dimensionless | 0.0225381 | 0.20 % | relative floor | 464.56 | 0.09 | 0.58 | 3.69 | yes |
| t23 | unbroken | none |  |  | lattice_constant | ni_fcc_npt_600K | 3.55255 Angstrom | 0.000710511 | 0.02 % | crystal floor | 0.18 | 0.18 | 0.07 | 8.24 | yes |
| t24 | broken | units_parameters | script | script text | lattice_constant | ag_fcc_npt_500K | 4.13198 Angstrom | 0.000826395 | 0.02 % | crystal floor | 37.46 | 0.15 | 0.16 | 4.63 | yes |
| t25 | broken | analysis_extraction | analysis | analyze.py text | self_diffusion_coefficient | lj_fluid_diffusion_rho0.60_T1.50 | 0.234454 sigma^2/tau | 0.0720925 | 30.75 % | seed spread | 2.53 | 0.13 | 0.22 | 12.08 | yes |
| t26 | broken | force_field | script | script text | potential_energy_per_atom | lj_binary_ka_nvt_T1.0 | -6.58149 epsilon_AA | 0.0189006 | 0.29 % | seed spread | 57.85 | 0.57 | 0.25 | 5.05 | yes |
| t27 | unbroken | none |  |  | potential_energy_standard_error | lj_liquid_nve_rho0.80_T1.10 | 0.00023664 epsilon | 2.97728e-05 | 12.58 % | seed spread | 0.52 | 0.52 | 0.44 | 21.26 | yes |
| t28 | unbroken | none |  |  | lattice_constant | cu_fcc_npt_300K | 3.63277 Angstrom | 0.000726553 | 0.02 % | crystal floor | 0.17 | 0.17 | 0.05 | 4.45 | yes |
| t29 | unbroken | none |  |  | rdf_first_peak_position | cu_liquid_npt_1600K | 2.47977 Angstrom | 0.0426037 | 1.72 % | seed spread | 0.24 | 0.24 | 0.25 | 4.59 | yes |
| t30 | unbroken | none |  |  | potential_energy_per_atom | cuni_fcc_npt_300K | -3.70553 eV | 0.00151614 | 0.04 % | seed spread | 0.58 | 0.58 | 0.27 | 8.86 | yes |
| t31 | broken | initialization | log | log | potential_energy_per_atom | cu_fcc_fixedV_300K | -3.50042 eV | 0.00025852 | 0.01 % | energy floor | 75.09 | 0.02 | 0.31 | 4.79 | yes |
| t32 | broken | sampling_uncertainty | outputs | script text | potential_energy_standard_error | argon_liquid_nve_95K | 7.37065e-05 kcal/mol | 9.54515e-06 | 12.95 % | seed spread | 7.01 | 0.32 | 0.69 | 20.51 | yes |
| t33 | broken | integration_stability | warning | script text | self_diffusion_coefficient | lj_fluid_diffusion_rho0.60_T1.50 | 0.235353 sigma^2/tau | 0.0529866 | 22.51 % | seed spread | 3.74 | 0.24 | 0.27 | 10.31 | yes |
| t34 | unbroken | none |  |  | density | argon_liquid_npt_90K | 1.37867 g/cm^3 | 0.006058 | 0.44 % | seed spread | 0.52 | 0.52 | 0.36 | 7.8 | yes |
| t35 | broken | analysis_extraction | warning | script text | potential_energy_per_atom | ag_fcc_npt_500K | -2.78101 eV | 0.00114512 | 0.04 % | seed spread | 1211659.58 | 0.54 | 0.57 | 2.18 | yes |
| t36 | broken | ensemble_thermostat | warning | script text | potential_energy_per_atom | ag_fcc_fixedV_500K | -2.78335 eV | 0.000579647 | 0.02 % | seed spread | 110.48 | 0.17 | 0.45 | 5.1 | yes |
| t37 | broken | analysis_extraction | analysis | analyze.py text | self_diffusion_coefficient | argon_liquid_nvt_95K | 2.60799 1e-5 cm^2/s | 0.485433 | 18.61 % | seed spread | 5.37 | 0.40 | 0.02 | 14.47 | yes |
| t38 | broken | ensemble_thermostat | script | script text | self_diffusion_coefficient | lj_fluid_diffusion_rho0.70_T1.30 | 0.13756 sigma^2/tau | 0.0298458 | 21.70 % | seed spread | 3.17 | 0.24 | 0.37 | 9.86 | yes |
| t39 | broken | analysis_extraction | analysis | analyze.py text | potential_energy_per_atom | cuni_fcc_npt_300K | -3.70569 eV | 0.00302084 | 0.08 % | seed spread | 612052.64 | 0.18 | 0.13 | 8.05 | yes |
| t40 | broken | initialization | log | script text | potential_energy_per_atom | cu_fcc_npt_300K | -3.50007 eV | 0.000523394 | 0.01 % | seed spread | 76.19 | 0.26 | 0.21 | 4.54 | yes |
| t41 | broken | initialization | warning | log | potential_energy_per_atom | lj_fluid_nvt_rho0.85_T1.50_random | -4.89049 epsilon | 0.015 | 0.31 % | energy floor | 2.71 | 0.32 | 0.04 | 4.56 | yes |
| t42 | broken | initialization | log | log | density | alcu_fcc_npt_300K | 3.23378 g/cm^3 | 0.00237213 | 0.07 % | seed spread | 2.32 | 0.29 | 0.26 | 6.39 | yes |

```json
{
  "counts": {
    "kind": {
      "broken": 32,
      "unbroken": 10
    },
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
    "evidence": {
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
    "underlying_simulations": 28,
    "most_tasks_on_one_simulation": 4
  },
  "broken_in_last_three_families": 14,
  "smallest_miss": {
    "task": "t42",
    "tolerances": 2.32
  },
  "largest_unbroken_deviation": 0.5802756460405362,
  "largest_held_out_twin_deviation": 0.5802756460405362,
  "largest_variant_deviation": 0.8008354483428969,
  "tolerance_set_by": {
    "seed spread": 32,
    "crystal floor": 5,
    "energy floor": 4,
    "relative floor": 1
  },
  "all_validated": true
}
```
