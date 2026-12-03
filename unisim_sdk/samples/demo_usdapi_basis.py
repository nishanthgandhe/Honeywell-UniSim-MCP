# Demo: usage of simulation basis manager to manipulate fluid and property package data using usdapi

import sys, os, time, pandas as pd
from pathlib import Path


# import api
from unisimconnect.usdapi import UniSimDesign, FluidPackage
from unisimconnect.usdpropspkgs import UsdPengRob, UsdGenNRTL

# print banner
print(60 * '-')
print(' Running Demo Case: demo_usdapi_basis.py')
print(60 * '-')

# set basis data
tic = time.perf_counter()
excelio = 'Pure Component Non-DIPPR Property Test List.xlsx'
comp_data = pd.read_excel(excelio, sheet_name='List')
toc = time.perf_counter()
print(f'\nData read in: {toc - tic:0.4f} seconds')

components = comp_data['Components'].tolist()
fluid_pkgs = ['PR','PR-LK','PR-Twu','Sour-PR','CPA','NRTL-RK','NRTL-PR']
prop_pkgs = ['PengRob','PengRob','PRTwu','SourPR','CPA','GenNRTL','GenNRTL']

# create usd instance
tic = time.perf_counter()

usdapp = None
use_remote = False
if use_remote:
    # define server location and credentials (invalid sample shown below)
    url = 'https://localhost' # <- replace with SimServer location
    credentials = ('email@domain.com', 'password', '1111-aa22-b3c4-de55-PER') # <- replace with valid credentials ('user-id', 'password', 'order-key')
    usdapp = UniSimDesign(visible=False, use_logger=True, use_remote=True, url=url, auth=credentials)
else:
    # else use local usd instance
    usdapp = UniSimDesign()

toc = time.perf_counter()
print(f'\nApp startup in: {toc - tic:0.4f} seconds')

# create new case
case_path = str(Path('basis.usc').resolve())
if os.path.exists(case_path): os.remove(case_path)
tic = time.perf_counter()
usdapp.add_case(case_path)
toc = time.perf_counter()
print(f'\nCase created in: {toc - tic:0.4f} seconds')

# get handle to case
usdcase = usdapp.simcase
# get handle to basis manager
basis_manager = usdcase.basis_manager

# initiate basis change
tic = time.perf_counter()
basis_manager.start_basis_change()

# add component list and populate
basis_manager.add_component_list('test component list')
basis_manager.add_components('test component list', components)

# add fluid packages with corresponding property package
for i in range(len(fluid_pkgs)):
    basis_manager.add_fluid_package(fluid_pkgs[i], prop_pkgs[i])

# get reference to fluid package object
fluid_packages = basis_manager.get_fluid_packages()

# set component list for each package
for key, item in fluid_packages.items():
    item.set_component_list('test component list')

# tweak some fluid package default settings
pp = fluid_packages['PR-LK'].get_property_package()
if isinstance(pp, UsdPengRob): pp.EnthalpyMethod = 1 # LK
pp = fluid_packages['NRTL-RK'].get_property_package()
if isinstance(pp, UsdGenNRTL): pp.VapourModel = 1 # RK
pp = fluid_packages['NRTL-PR'].get_property_package()
if isinstance(pp, UsdGenNRTL): pp.VapourModel = 3 # PR

# finalize basis change
basis_manager.end_basis_change()
toc = time.perf_counter()
print(f'\nBasis setup in: {toc - tic:0.4f} seconds')

# add material stream to case and tweak T,flow,vf
for key in fluid_packages.keys():
    liq_stream_name = key + "-Liq"
    usdapp.add_material_stream(liq_stream_name)
    strm_pr_liq = usdapp.get_stream(liq_stream_name)
    strm_pr_liq.temperature = 25
    strm_pr_liq.vapour_fraction = 0.0
    strm_pr_liq.molar_flow = 100
    vap_stream_name = key + "-Vap"
    usdapp.add_material_stream(vap_stream_name)
    strm_pr_vap = usdapp.get_stream(vap_stream_name)
    strm_pr_vap.temperature = 25
    strm_pr_vap.vapour_fraction = 0.0
    strm_pr_vap.molar_flow = 100

# save case
usdapp.simcase.save()

# close case
usdapp.simcase.close()

# quit app
usdapp.quit()
