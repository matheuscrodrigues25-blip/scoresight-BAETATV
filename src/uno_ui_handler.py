from functools import partial
from os import environ
from PySide6.QtGui import QStandardItemModel, QStandardItem
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QInputDialog,
    QMessageBox,
    QPushButton,
    QWidget,
)

from theme import button_text_color, media_icon

from text_detection_target import TextDetectionTarget
from ui_mainwindow import Ui_MainWindow
from uno_output import UNOAPI
from sc_logging import logger
from storage import fetch_data, store_data

standard_uno_mapping = {
    "Time": "SetMatchTime",
    "Home Score": "SetGoalsHome",
    "Away Score": "SetGoalsAway",
    "Period": "SetPeriod",
}


class UNOUIHandler:
    def __init__(self, ui: Ui_MainWindow):
        self.ui = ui
        self.unoUpdater = None
        self.unoUiSetup()

    def globalSettingsChanged(self, settingName, value):
        store_data("scoresight.json", settingName, value)

    def unoConnectionChanged(self):
        # Update the existing updater: recreating it stopped the output while the
        # button still showed it as running.
        url = self.ui.lineEdit_unoUrl.text().strip()
        self.unoUpdater.set_endpoint(url)
        if fetch_data("scoresight.json", "uno_url") != url:
            self.globalSettingsChanged("uno_url", url)

    def unoMappingEdited(self, *_):
        # dataChanged passes (topLeft, bottomRight, roles): a user edit is stored
        self.unoMappingChanged(True)

    def unoMappingChanged(self, shouldUpdateStorage: bool):
        mapping = {}
        model = self.ui.tableView_unoMapping.model()
        if isinstance(model, QStandardItemModel):
            for i in range(model.rowCount()):
                item = model.item(i, 0)
                value = model.item(i, 1)
                if item and value:
                    mapping[item.text()] = value.text()
            if shouldUpdateStorage:
                self.globalSettingsChanged("uno_mapping", mapping)
            self.unoUpdater.set_field_mapping(mapping)
        else:
            logger.error("unoMappingChanged: model is not a QStandardItemModel")

    def unoUiSetup(self):
        # populate the UNO connection from storage
        self.ui.lineEdit_unoUrl.setText(
            fetch_data(
                "scoresight.json",
                "uno_url",
                "https://app.overlays.uno/apiv2/controlapps/.../api",
            )
        )
        # apply a URL change once it's typed (Enter or leaving the field), not on
        # every keystroke
        self.ui.lineEdit_unoUrl.editingFinished.connect(self.unoConnectionChanged)

        # create the unoUpdater
        self.unoUpdater = UNOAPI(
            self.ui.lineEdit_unoUrl.text().strip(),
            {},
        )
        self.basketballCheck = QCheckBox("UNO Basketball Smart Sync")
        self.basketballCheck.setToolTip(
            "Basquete: selecione a modalidade, calibre os campos e ajuste "
            "o tempo inicial no UNO antes de iniciar."
        )
        layout = self.ui.widget_uno_props.layout()
        layout.addWidget(self.basketballCheck)
        self.basketballControls = QWidget()
        controls = QHBoxLayout(self.basketballControls)
        controls.setContentsMargins(0, 0, 0, 0)
        self.basketballDryRun = QCheckBox("Dry run / Teste")
        self.basketballDryRun.setToolTip(
            "Registra comandos no log sem consumir a API do UNO."
        )
        self.basketballDryRun.setChecked(True)
        self.unoUpdater.set_basketball_dry_run(True)
        self.basketballDryRun.toggled.connect(self.unoUpdater.set_basketball_dry_run)
        self.basketballResync = QPushButton("Resync / Sincronizar")
        self.basketballResync.setToolTip(
            "Reenvia os dados atuais. Ajuste o tempo no UNO manualmente."
        )
        self.basketballResync.clicked.connect(self.unoUpdater.reset_basketball)
        controls.addWidget(self.basketballDryRun)
        controls.addWidget(self.basketballResync)
        layout.addWidget(self.basketballControls)
        self.basketballCorrection = QCheckBox("Sincronização direta dos relógios UNO")
        self.basketballCorrection.setToolTip(
            "Consulta o tempo real via GET e corrige diferenças via PATCH. "
            "Preserva a duração do período e os presets de ataque. "
            "Ative somente após testar com seu overlay."
        )
        self.basketballCorrection.toggled.connect(
            self.unoUpdater.set_basketball_direct_clock
        )
        layout.addWidget(self.basketballCorrection)
        self.auxPhoneLink = QPushButton("Link da câmera auxiliar")
        self.auxPhoneLink.clicked.connect(self.showAuxPhoneLink)
        layout.addWidget(self.auxPhoneLink)
        self.basketballCheck.setChecked(
            fetch_data("scoresight.json", "uno_basketball", False)
            and not self.unoUpdater.essentials
        )
        self.unoUpdater.set_basketball(self.basketballCheck.isChecked())
        self.basketballCheck.toggled.connect(self.set_basketball)
        self.refresh_basketball_controls()
        # add standard item model to the tableView_unoMapping
        self.ui.tableView_unoMapping.setModel(QStandardItemModel())
        mapping = fetch_data("scoresight.json", "uno_mapping", {})
        if mapping:
            self.unoUpdater.set_field_mapping(mapping)

        self.ui.tableView_unoMapping.model().dataChanged.connect(self.unoMappingEdited)

        self.ui.toolButton_toggleUno.toggled.connect(self.toggleUNO)

        # Connect the "Also resend unchanged values" checkbox
        self.ui.checkBox_uno_send_same.setChecked(
            fetch_data("scoresight.json", "uno_send_same", False)
        )
        self.ui.checkBox_uno_send_same.stateChanged.connect(
            partial(self.globalSettingsChanged, "uno_send_same")
        )

        # connect the "essentials" checkbox
        self.ui.checkBox_uno_essentials.setChecked(
            fetch_data("scoresight.json", "uno_essentials", False)
        )
        self.ui.checkBox_uno_essentials.stateChanged.connect(self.set_uno_essentials)
        # show/ hide widget_uno_essentials_details based on the checkbox
        self.ui.widget_uno_essentials_details.setVisible(
            self.ui.checkBox_uno_essentials.isChecked()
        )

        # connect lineEdit_uno_essentials_id
        self.ui.lineEdit_uno_essentials_id.setText(
            fetch_data("scoresight.json", "uno_essentials_id", "")
        )
        self.ui.lineEdit_uno_essentials_id.textChanged.connect(
            partial(self.globalSettingsChanged, "uno_essentials_id")
        )

    def refresh_basketball_controls(self):
        enabled = self.basketballCheck.isChecked()
        self.basketballControls.setVisible(enabled)
        self.basketballCorrection.setVisible(enabled)
        self.auxPhoneLink.setVisible(
            enabled and environ.get("SCORESIGHT_DUAL_PHONE") == "1"
        )
        self.ui.tableView_unoMapping.setEnabled(not enabled)
        self.ui.checkBox_uno_send_same.setEnabled(not enabled)

    def showAuxPhoneLink(self):
        from phone_camera import page_url, server_port

        port = server_port()
        parent = self.auxPhoneLink.window()
        if port is None:
            QMessageBox.information(
                parent,
                "Câmera auxiliar",
                "Abra a fonte principal primeiro.",
            )
            return
        QInputDialog.getText(
            parent,
            "Câmera auxiliar",
            f"Porta HTTPS local: {port}. Copie o link privado para o celular.",
            text=page_url(port),
        )

    def set_basketball(self, value):
        if value:
            self.ui.checkBox_uno_essentials.setChecked(False)
        self.unoUpdater.set_basketball(value)
        self.globalSettingsChanged("uno_basketball", value)
        self.refresh_basketball_controls()

    def set_uno_essentials(self, value):
        if value:
            self.basketballCheck.setChecked(False)
        self.globalSettingsChanged("uno_essentials", value)
        self.ui.widget_uno_essentials_details.setVisible(value)

    def restoreUiState(self):
        """Show the current URL and running state again, e.g. after
        retranslateUi() reset the field and the button to the .ui defaults."""
        self.ui.lineEdit_unoUrl.setText(self.unoUpdater.endpoint)
        self.ui.toolButton_toggleUno.setChecked(self.unoUpdater.running)
        self._updateToggleText(self.unoUpdater.running)
        self.refresh_basketball_controls()

    def _updateToggleText(self, running):
        button = self.ui.toolButton_toggleUno
        button.setText(
            QCoreApplication.translate("MainWindow", "Stop sending")
            if running
            else QCoreApplication.translate("MainWindow", "Start sending")
        )
        button.setIcon(
            media_icon(
                "stop" if running else "play", button_text_color(button.palette())
            )
        )
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

    def refreshToggleButton(self):
        """Redraw the start/stop button, e.g. after a light/dark switch."""
        self._updateToggleText(self.ui.toolButton_toggleUno.isChecked())

    def toggleUNO(self, value):
        if not self.unoUpdater:
            return
        self._updateToggleText(value)
        if value:
            self.unoUpdater.start()
        else:
            self.unoUpdater.stop()

    def updateUNOTable(self, detectionTargets: list[TextDetectionTarget]):
        mapping_storage = fetch_data("scoresight.json", "uno_mapping")
        model = QStandardItemModel()
        model.blockSignals(True)

        for box in detectionTargets:
            items = model.findItems(box.name, Qt.MatchFlag.MatchExactly)
            if len(items) == 0:
                row = model.rowCount()
                model.insertRow(row)
                model.setItem(row, 0, QStandardItem(box.name))
                model.item(row, 0).setFlags(Qt.ItemFlag.ItemIsEnabled)
            else:
                item = items[0]
                row = item.row()

            if mapping_storage and box.name in mapping_storage:
                new_item_value = mapping_storage[box.name]
            else:
                # only the boxes of the standard UNO templates have a command
                # by default. Others used to get a command named after the box,
                # which templates answer with HTTP 400 while it still counts
                # against overlays.uno's daily limit.
                new_item_value = standard_uno_mapping.get(box.name, "")
            model.setItem(row, 1, QStandardItem(new_item_value))

        for i in range(model.rowCount() - 1, -1, -1):
            item = model.item(i, 0)
            if not any([box.name == item.text() for box in detectionTargets]):
                model.removeRow(i)

        model.blockSignals(False)
        self.ui.tableView_unoMapping.setModel(model)
        self.ui.tableView_unoMapping.model().dataChanged.connect(self.unoMappingEdited)
        self.unoMappingChanged(False)
