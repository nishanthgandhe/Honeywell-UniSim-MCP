import os

from unisimconnect.usdapi import UniSimDesign

# create instance
usdapp = UniSimDesign(use_logger=True)
# destroy instance
usdapp.quit()