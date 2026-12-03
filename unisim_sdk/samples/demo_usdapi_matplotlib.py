# Demo: usage of usdapi stripchart features together with matplotlib

import sys, os, time
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.ticker as tick

from pathlib import Path


# import api
from unisimconnect.usdapi import UniSimDesign, StripChart

def get_xyvals(chart):
    ''' Convenience routine to pull in new data and provide new x any y values fro plotting '''
    chart.update()   # Update the charts internal buffers with latest data
    sample_freq = 1  # Change this if you want the 10 or 30 second intervals associated with stripchart 1
    vals = chart.get_scaled_values(sample_freq)
    # Now figure out the x axis based on the latest ands oldest times we are representing
    newest_time = chart.last_time
    oldest_time = chart.last_time - (len(vals[0]) * sample_freq)
    # Set the x tick layout according to the oldest and newest data wrt to sampling freq.
    xvals = np.arange(oldest_time, newest_time, sample_freq)
    # convert to numpy array for easier processing
    yvals = np.array(vals)

    return xvals, yvals

def stime_fmt(x, y=None):
    ''' Convert total sim seconds into hhh:mm:ss.tt for display '''
    m, s = divmod(int(x), 60)
    h, m = divmod(m, 60)
    ret = f'{h:03d}:{m:02d}:{s:02d}'
    return ret

def plot_vals(chart, axes):

    # Get all the values for the variables in the chart
    xvals, yvals = get_xyvals(chart)
    tags = chart.tag_info
    ypos = 0.94  # Initial position for text
    # Get the default plot colours so they can be re-used to draw the text in same colour as line
    cycle = plt.rcParams['axes.prop_cycle'].by_key()['color']

    # For each tag draw the point values and the latest value
    for idx, yv in enumerate(yvals):
        if tags[idx].show:
            leg = f'{tags[idx].name}'
            axes.text(0.8, ypos, 
                    '{:.2f}'.format(tags[idx].current) + f'({tags[idx].unit})',
                    transform=axes.transAxes, color=cycle[idx])
            axes.plot(xvals, yv, label=leg)
            ypos = ypos - 0.05
    axes.legend( bbox_to_anchor=(1.01, 1), loc = 'upper left')
    # Change the seconds to hours, mins secs in x axis
    axes.xaxis.set_major_formatter(tick.FuncFormatter(stime_fmt))
    # Don't allow any more than 5 labels in x axis as they overwrite
    axes.xaxis.set_major_locator(plt.MaxNLocator(5))

##################################################################################################
# Main program
##################################################################################################

if __name__ == '__main__':

    case_name = 'comploop.usc'
    case_path = str(Path(f'{case_name}').resolve())

    # print banner
    print(60 * '-')
    print(' Running Demo Case: demo_usdapi_matplotlib.py')
    print(60 * '-')

    # create usd instance and open case
    tic = time.perf_counter()
    usdapp = UniSimDesign(case_path, use_logger=True)
    integrator = usdapp.simcase.integrator

    toc = time.perf_counter()
    print(f'\nApplication startup in: {toc - tic:0.4f} seconds')
    chart = StripChart(usdapp.simcase, 'StripChart1')

    tags = chart.get_tags()
    units = chart.get_units()

    secs = integrator.get_time()
    vals = chart.get_history()
    print(f'Simulation Time: {secs}')

    # Now show a plot
    # Interactive mode - needed for updates
    plt.ion()
    fig, axes = plt.subplots()
    fig.set_figwidth(8)
    # Now plot the points
    plot_vals(chart, axes)
    fig.tight_layout()
    # And display the figure
    fig.show()

    # Set to real time and run 5 seconds then update value
    stepsize = integrator.get_step_size()
    target = int (10 / stepsize)
    integrator.set_multiple_step_count(target)

    # Change feed pressure to provoke value changes
    newval = 120.0
    oldval = usdapp.get_value_by_moniker('FlowSht.1/StreamObject.400(15):Pressure.502.0')
    usdapp.set_value_by_moniker('FlowSht.1/StreamObject.400(15):Pressure.502.0', newval)
    print(f'Changed Feed Pressure from {oldval} to {newval}')

    # Run for a couple of minutes - updating every 10 secs with latest values
    for x in range(12):
        integrator.step_multiple()
        secs = integrator.get_time()
        print(f'Simulation Time: {secs} Updating chart')
        axes.cla()
        plot_vals(chart, axes)
        fig.canvas.draw()
        fig.canvas.flush_events()
        time.sleep(1)

    # close case
    usdapp.simcase.close()

    # quit app
    usdapp.quit()
