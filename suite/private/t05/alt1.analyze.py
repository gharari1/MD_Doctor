"""Standard error of the mean from short block averages, regrouped into 400 long blocks."""
import json

import numpy as np

x = np.loadtxt("pe_blocks.dat")[:, 1]
n = 400
length = len(x) // n
blocks = x[:n * length].reshape(n, length).mean(axis=1)
print(json.dumps({"metric": "potential_energy_standard_error", "value": float(blocks.std(ddof=1) / np.sqrt(n)),
                  "units": "eV"}))
