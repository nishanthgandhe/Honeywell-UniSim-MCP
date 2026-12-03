# Demo: basic usage of usdapi for accessing existing PDT

import sys, os, time
from pathlib import Path


# import api
from unisimconnect.usdapi import UniSimDesign

# set case name/location
case_name = 'processdatatable.usc'
case_path = str(Path(f'{case_name}').resolve())

# print banner
print(60 * '-')
print(' Running Demo Case: demo_usdapi_pdt.py')
print(60 * '-')

# create usd instance and open case
tic = time.perf_counter()

usdapp = None
use_remote = False
if use_remote:
    # define server location and credentials (invalid sample shown below)
    url = 'https://localhost' # <- replace with SimServer location
    credentials = ('email@domain.com', 'password', '1111-aa22-b3c4-de55-PER') # <- replace with valid credentials ('user-id', 'password', 'order-key')
    usdapp = UniSimDesign(case_path=case_path, visible=False, use_logger=True, use_remote=True, url=url, auth=credentials)
else:
    # else use local usd instance
    usdapp = UniSimDesign(case_path)

toc = time.perf_counter()
print(f'\nApp startup in: {toc - tic:0.4f} seconds\n')

pdt = usdapp.get_pdt('ProcData1')

# extract all the read_tags from the table
taginfo = pdt.get_all_read_tags()
request_collection = {} # key:index dictionary list
print('Tags with Read Attribute from get_all_read_tags():')
for i in range(len(taginfo)):
    key, value, unit, idx = taginfo[i]
    request_collection[key] = [ idx, value, unit ]
    print(f'Tag: {key} {value} {unit}')

# now grab info from the provided key:index dict
selected_tags = pdt.get_values(request_collection)

# unravel the returned list to print out results
print('\nTags with Read Attribute from get_values():')
for i in range(len(selected_tags)):
    key, value, unit, _ = selected_tags[i]
    print(f'Tag: {key} {value} {unit}')

# extract all the write_tags from the table
taginfo2 = pdt.get_all_write_tags()
request_collection2 = {} # key:list dictionary
print('\nTags with Write Attribute from get_all_write_tags():')
for i in range(len(taginfo2)):
    key, value, unit, idx = taginfo2[i]
    if len(key) > 1: # Only try writing the values that we know are user-settable - as usd 'black' values are calculated
        request_collection2[key] = [idx, value + 1, unit] # must be list
    print(f'Tag: {key} {value} {unit}')

# set writeable tags to new values
print('\nIncrementing Tags with Write Attribute by 1 via set_values():')

pdt.set_values(request_collection2)

# get revised tags
selected_tags2 = pdt.get_values(request_collection2)

# unravel the returned list to print out results
print('\nTags with Write Attribute (non-calculated) after increment from get_values():')
for i in range(len(selected_tags2)):
    key, value, unit, _ = selected_tags2[i]
    print(f'Tag: {key} {value} {unit}')

# close case
usdapp.simcase.close()

# quit app
usdapp.quit()
