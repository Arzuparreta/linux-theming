import QtQuick
import QtQuick.Dialogs

Item {
    id: pickers
    required property QtObject controller
    readonly property bool anyVisible: wallpaperPicker.visible || folderPicker.visible || exportPicker.visible
    visible: false

    function openWallpaper(folderUrl) {
        if (folderUrl) wallpaperPicker.currentFolder = folderUrl
        wallpaperPicker.open()
    }
    function closeWallpaper() { wallpaperPicker.close() }
    function openFolder(folderUrl) {
        if (folderUrl) folderPicker.currentFolder = folderUrl
        folderPicker.open()
    }
    function closeFolder() { folderPicker.close() }
    function openExport() { exportPicker.open() }

    FileDialog {
        id: wallpaperPicker
        objectName: "wallpaperPicker"
        options: FileDialog.DontUseNativeDialog
        title: "Choose an image for the palette"
        nameFilters: ["Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)", "All files (*)"]
        onAccepted: pickers.controller.chooseWallpaper(selectedFile.toString())
    }

    FolderDialog {
        id: folderPicker
        objectName: "wallpaperFolderPicker"
        options: FolderDialog.DontUseNativeDialog
        title: "Choose a folder of images"
        onAccepted: pickers.controller.chooseFolder(selectedFolder.toString())
    }

    FileDialog {
        id: exportPicker
        options: FileDialog.DontUseNativeDialog
        title: "Save a new theme file"
        fileMode: FileDialog.SaveFile
        defaultSuffix: "conf"
        onAccepted: pickers.controller.saveExport(selectedFile.toString())
    }
}
