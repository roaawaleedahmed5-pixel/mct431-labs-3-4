# MCT 431 Industrial Networks

Two separate reports from the MQTT and CoAP experiments performed on an ESP32 on 30 December 2026.

| Lab | Public report | Source | Evidence |
| --- | --- | --- | --- |
| 3, MQTT | [PDF](reports/MCT431_Lab_3_MQTT_Report.pdf), [Word](reports/MCT431_Lab_3_MQTT_Report.docx) | [Host client](mqtt_client.py), [ESP32 program](board/mqtt_board.py) | [Transcripts and decoded packet fields](evidence/mqtt/) |
| 4, CoAP | [PDF](reports/MCT431_Lab_4_CoAP_Report.pdf), [Word](reports/MCT431_Lab_4_CoAP_Report.docx) | [Host client](coap_client.py), [wire format](coap_wire.py), [ESP32 program](board/coap_board.py) | [Repeat trial](evidence/repeat/coap/), [initial GET trial](evidence/coap/) |

Public copies omit the student IDs. MQTT identifiers derived from a student ID appear with the label `lab` in the public copies. The packet evidence is available as decoded CSV exports.

## Reproducing the experiments

1. Install [MicroPython for ESP32](https://micropython.org/download/ESP32_GENERIC/) and the board package `umqtt.simple`. Copy `coap_wire.py` and the three files in `board/` to the ESP32 filesystem root.
2. Connect the board and laptop to the same IPv4 network. Install the [host requirements](requirements.txt) and start the broker with `python tools/broker.py LAPTOP_IP`. MQTT uses TCP port 1883 and CoAP uses UDP port 5683.
3. Run `python tools/run_labs.py STUDENT_ID BOARD_IP LAPTOP_IP CAPTURE_INTERFACE both --output RUN_DIRECTORY`. Supply the smaller student ID and the Wireshark interface GUID. The runner uses COM3.
