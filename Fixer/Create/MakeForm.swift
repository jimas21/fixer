import SwiftUI
import UIKit

/// What is in Make's form. While another mode is shown it waits here, in memory only.
struct MakeForm {
    var kind = "picture", recipeID = "", shape = "square"
    var texts: [String: String] = [:], numbers: [String: Double] = [:], menus: [String: String] = [:]
    var fixedSeed: Int?
    var loras: [CreateScreen.LoraPick] = [], videoLoras: [CreateScreen.LoraPick] = []
    var loraExtra: [String: String] = [:]
    var chosen: Set<String> = []
    var photo: UIImage?, morePhotos: [UIImage] = [], photoMode = "edit", strength = 0.6
    var videoPrompt = "", videoPhoto: UIImage?, videoPhotoID: UUID?
    var workingID: UUID?, changeText = "", target = MakeTarget.new
    var stylePrefix = "", styleSuffix = "", videoPrefix = "", videoSuffix = ""
    var applied: AppliedStyle?, appliedMacroID: String?
    var running: Task<Void, Never>?, runToken: UUID?, status: String?, progress = 0.0
}

extension CreateScreen {
    var form: MakeForm {
        var f = MakeForm()
        f.kind = mode
        f.recipeID = recipeID
        f.shape = shape
        f.texts = texts
        f.numbers = numbers
        f.menus = menus
        f.fixedSeed = fixedSeed
        f.loras = loras
        f.videoLoras = videoLoras
        f.loraExtra = loraExtra
        f.chosen = chosen
        f.photo = photo
        f.morePhotos = morePhotos
        f.photoMode = photoMode
        f.strength = strength
        f.videoPrompt = videoPrompt
        f.videoPhoto = videoPhoto
        f.videoPhotoID = videoPhotoID
        f.workingID = workingID
        f.changeText = changeText
        f.target = target
        f.stylePrefix = stylePrefix
        f.styleSuffix = styleSuffix
        f.videoPrefix = videoPrefix
        f.videoSuffix = videoSuffix
        f.applied = applied
        f.appliedMacroID = appliedMacroID
        f.running = running
        f.runToken = runToken
        f.status = status
        f.progress = progress
        return f
    }

    func fillForm(_ f: MakeForm) {
        mode = f.kind
        recipeID = f.recipeID
        shape = f.shape
        texts = f.texts
        numbers = f.numbers
        menus = f.menus
        fixedSeed = f.fixedSeed
        loras = f.loras
        videoLoras = f.videoLoras
        loraExtra = f.loraExtra
        chosen = f.chosen
        photo = f.photo
        morePhotos = f.morePhotos
        photoMode = f.photoMode
        strength = f.strength
        videoPrompt = f.videoPrompt
        videoPhoto = f.videoPhoto
        videoPhotoID = f.videoPhotoID
        workingID = f.workingID
        changeText = f.changeText
        target = f.target
        stylePrefix = f.stylePrefix
        styleSuffix = f.styleSuffix
        videoPrefix = f.videoPrefix
        videoSuffix = f.videoSuffix
        applied = f.applied
        appliedMacroID = f.appliedMacroID
        running = f.running
        runToken = f.runToken
        status = f.status
        progress = f.progress
        preview = nil
    }

    /// The app's mode changed. The form stays in the mode it was filled in. Only a switch Fixer made itself, for something
    /// 18+ tapped in this form, takes a copy along; nothing ever comes back out of a mode.
    func modeChanged(from old: AppMode, to now: AppMode) {
        var back = false
        if now.room != formRoom {
            if forms[formRoom] == nil { forms[formRoom] = form }    // `needAdultMode` has kept it as it was before the tap
            if modes.switched?.to == now.name {
                forms[now.room] = nil
                workingID = nil
                changeText = ""
                target = .new
                running = nil
                runToken = nil
                status = nil
                progress = 0
                preview = nil
            } else {
                let kept = forms.removeValue(forKey: now.room)
                back = kept != nil
                var next = MakeForm()
                next.kind = mode
                next.recipeID = recipeID
                next.shape = shape
                fillForm(kept ?? next)
                makePage = nil
                macroModelKept = nil
                router.makeAgain = nil
            }
            viewing = nil
            formRoom = now.room
        }
        // A form that comes back keeps the model it had.
        if now.adult != old.adult, !(back && now.adult) { explicitSwitchChanged(now.adult) }
    }
}
