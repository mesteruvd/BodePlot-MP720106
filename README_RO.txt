README_Bode_USB_DeepMem.txt
============================================================

Proiect: Bode USB DeepMem pentru osciloscop Multicomp Pro MP720106
Autor proiect: Dragos Voicu
Varianta: Python + PyQt5 + Matplotlib + PyUSB
Instrument testat: multicomp pro,MP720106,2233003,V4.0.0

============================================================
1. Ce este acest proiect
============================================================

Acest soft transforma osciloscopul Multicomp Pro MP720106 intr-un analizor Bode / FRA
(Frequency Response Analyzer) de joasa frecventa.

Ansamblul foloseste:
  - generatorul intern al osciloscopului
  - CH1 ca intrare de referinta, Vin
  - CH2 ca iesire masurata, Vout
  - achizitie Deep Memory 100K
  - procesare lock-in software pentru amplitudine si faza

Masoara:
  - Gain = 20 log10(Vout / Vin), in dB
  - Phase = faza Vout fata de Vin, in grade

Nu este VNA RF adevarat. Nu masoara parametri S si adaptare 50 ohmi.
Este insa un FRA/Bode plotter foarte util pentru:
  - filtre RC / audio
  - amplificatoare audio
  - raspuns in frecventa
  - analiza bucle SMPS, cu injectie corecta si izolare adecvata

============================================================
2. Fisiere importante
============================================================

Versiuni stabile recomandate:

  bode_usb_deepmem_STABIL_terminal.py
      Varianta terminal, fara GUI.

  bode_usb_deepmem_gui_STABIL_v1.py
      Prima varianta GUI simpla.

  bode_usb_deepmem_gui_v2_settings_OK.py
      GUI cu Open Folder si Save/Load Settings.

  bode_usb_deepmem_gui_v3_table_OK.py
      GUI cu tabel live.

  bode_usb_deepmem_gui_v4_tabs_OK.py
      GUI cu tab-uri Measure / Files / Instrument.

  bode_usb_deepmem_gui_v5_presets_OK.py
      GUI cu preseturi de masurare. Aceasta este varianta recomandata curenta.

Fisier de lucru recomandat:
  bode_usb_deepmem_gui_v5_presets.py

============================================================
3. Dependente Ubuntu
============================================================

Instalare pachete:

  sudo apt update
  sudo apt install python3-pyqt5 python3-matplotlib python3-usb dbus-x11

Test:

  python3 -c "import PyQt5, matplotlib, usb.core; print('OK GUI + USB')"

============================================================
4. Regula udev pentru rulare fara sudo
============================================================

Osciloscopul USB are:

  VID = 5345
  PID = 1234

Creeaza regula:

  sudo tee /etc/udev/rules.d/99-mp720106.rules > /dev/null << 'EOF'
  SUBSYSTEM=="usb", ATTR{idVendor}=="5345", ATTR{idProduct}=="1234", MODE="0666", GROUP="plugdev"
  EOF

Reincarca regulile:

  sudo udevadm control --reload-rules
  sudo udevadm trigger

Scoate si baga la loc cablul USB.

Verifica:

  lsusb | grep 5345

Ruleaza softul fara sudo:

  cd ~/proiecte/lab/BodePlot/Teste
  python3 bode_usb_deepmem_gui_v5_presets.py

Daca nu merge accesul USB:

  sudo usermod -aG plugdev $USER

Apoi logout/login sau restart.

============================================================
5. Setari obligatorii pe osciloscop
============================================================

Recomandat:

  DEPMEM = 100K

Motiv:
  - USB + DeepMem 100K functioneaza stabil
  - ofera 100000 sample-uri pe canal
  - faza este foarte curata
  - transferul este rapid si sigur

Nu folosi pentru aceasta versiune:
  - DeepMem 1M
  - DeepMem 40M

Aceste moduri pot produce transferuri incomplete sau lente.

============================================================
6. Conexiuni recomandate
============================================================

Pentru masurare transfer Vout/Vin:

  Generator OUT  -> intrarea circuitului testat
  CH1            -> Vin / referinta
  CH2            -> Vout / iesire circuit

Masa generatorului, CH1 si CH2 este comuna la osciloscop.
Atentie la surse SMPS: nu conecta direct pe partea primara sau pe puncte aflate la potential periculos.

Pentru SMPS loop measurement se recomanda:
  - transformator de injectie
  - injectie mica, de exemplu 20 mVpp - 100 mVpp
  - izolare corespunzatoare
  - atentie la masa osciloscopului

============================================================
7. Rulare GUI
============================================================

Intra in folder:

  cd ~/proiecte/lab/BodePlot/Teste

Ruleaza:

  python3 bode_usb_deepmem_gui_v5_presets.py

Daca folosesti inca sudo:

  sudo $(which python3) bode_usb_deepmem_gui_v5_presets.py

Dar varianta corecta este fara sudo, cu regula udev.

============================================================
8. Preseturi de masurare
============================================================

Preseturi disponibile in v5:

  Custom
      Lasa setarile curente.

  RC / Audio 10 Hz - 100 kHz
      Start: 10 Hz
      Stop: 100 kHz
      Points/decade: 10
      Amplitude: 1 Vpp
      Coupling: AC
      Autoscale: ON

  Audio 20 Hz - 20 kHz
      Start: 20 Hz
      Stop: 20 kHz
      Points/decade: 12
      Amplitude: 1 Vpp
      Coupling: AC
      Autoscale: ON

  SMPS Loop 10 Hz - 100 kHz
      Start: 10 Hz
      Stop: 100 kHz
      Points/decade: 10
      Repeats: 2
      Amplitude: 0.05 Vpp
      Coupling: AC
      Autoscale: ON
      Atentie: foloseste injectie si izolare corecta.

  Fast Check 100 Hz - 10 kHz
      Start: 100 Hz
      Stop: 10 kHz
      Points/decade: 5
      Amplitude: 1 Vpp
      Pentru verificari rapide.

============================================================
9. Tab-uri GUI
============================================================

Tab Measure:
  - setari sweep
  - preseturi
  - Start / Stop
  - Save/Load Settings
  - grafic Gain + Phase
  - tabel live cu punctele masurate

Tab Files:
  - ultimul CSV salvat
  - ultimul PNG salvat
  - Open Folder
  - Save PNG Manual
  - Clear Paths

Tab Instrument:
  - Test Connection
  - Scope RUN
  - Scope STOP
  - Generator OFF

============================================================
10. Fisiere generate
============================================================

La finalul masurarii, softul salveaza automat:

  bode_usb_deepmem_gui_YYYYMMDD_HHMMSS.csv
  bode_usb_deepmem_gui_YYYYMMDD_HHMMSS.png

CSV-ul contine, printre altele:

  freq_hz
  gain_db
  phase_deg
  timebase
  samplerate
  ch1_scale
  ch2_scale
  vpp1_counts
  vpp2_counts
  gain_fft_db
  phase_method
  datalen
  repeats

Pentru analiza foloseste in principal:
  - freq_hz
  - gain_db
  - phase_deg

Campul phase_zero_cross_deg este auxiliar si nu trebuie folosit ca rezultat principal.

============================================================
11. Metoda de calcul
============================================================

Amplitudine:
  - se citeste Deep Memory
  - se elimina offset-ul median
  - se calculeaza Vpp robust din percentile 1% - 99%
  - se compenseaza scalele diferite CH1/CH2
  - Gain = 20 log10(Vout/Vin)

Faza:
  - metoda principala este lock-in software la frecventa comandata
  - foloseste toate sample-urile DeepMem
  - calculeaza faza CH2 - CH1
  - rezultatul este normalizat intre -180 deg si +180 deg

Metoda este foarte stabila pentru filtre si raspunsuri lineare.

============================================================
12. Rezultat de validare cu filtru RC
============================================================

Montaj testat:
  R = 4.2956 kohm
  C = 56.1 nF
  sarcina osciloscop = 1 Mohm

Frecventa teoretica de taiere:
  aproximativ 663 Hz

Rezultate tipice masurate:
  630.96 Hz   Gain aproximativ -2.83 dB   Phase aproximativ -43.9 deg
  1 kHz       Gain aproximativ -5.16 dB   Phase aproximativ -56.35 deg
  10 kHz      Gain aproximativ -23.56 dB  Phase aproximativ -86.0 deg
  100 kHz     Gain aproximativ -43.27 dB  Phase aproximativ -89.65 deg

Concluzie:
  faza si amplitudinea urmaresc foarte bine teoria.

============================================================
13. Observatii importante
============================================================

1. Osciloscopul face RUN/STOP in timpul masurarii.
   Este normal:
     RUN -> STOP -> citeste DeepMem -> RUN

2. Autoscale-ul CH2 poate schimba scara verticala in timpul masurarii.
   Este normal si ajuta la frecvente mari, cand semnalul scade.

3. Mesajele dconf / XDG apar de obicei cand GUI-ul ruleaza cu sudo.
   Solutia corecta este regula udev si rularea fara sudo.

4. Daca apare QSocketNotifier la inchidere, dar programul a functionat,
   poate fi doar un avertisment Qt la inchiderea aplicatiei.

5. Pentru masuratori serioase:
   - foloseste cabluri scurte
   - evita buclele de masa
   - verifica nivelurile
   - nu suprasolicita intrarile osciloscopului

============================================================
14. Dezvoltare viitoare
============================================================

Idei pentru versiunile urmatoare:

  v6:
    - moduri de lucru: Voltage Transfer / Audio Gain / SMPS Loop
    - avertismente pentru SMPS

  v7:
    - export raport PDF

  v8:
    - incarcare CSV vechi si afisare peste grafic

  v9:
    - mai multe curbe suprapuse

  v10:
    - calibrare cablu / fixture
    - corectie de amplitudine si faza

============================================================
15. Comanda rapida recomandata
============================================================

  cd ~/proiecte/lab/BodePlot/Teste
  python3 bode_usb_deepmem_gui_v5_presets.py

============================================================
Sfarsit README
============================================================
