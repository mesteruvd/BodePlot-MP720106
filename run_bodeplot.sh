#!/bin/bash

mkdir -p "$HOME/BodePlot/saved"
cd "$HOME/BodePlot/saved"

QT_QPA_PLATFORM=xcb python3 /opt/BodePlot/bin/bodeplot.py
