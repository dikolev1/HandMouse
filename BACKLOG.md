# Hand Mouse backlog

Issues from the design review. Priorities reflect suggested order for future work.

## Prevent unintended actions

- [ ] **Make Close window opt-in.** The Basic profile sends Alt+F4 after a one-second hold. Add visible countdown feedback and let the user cancel by releasing.
- [ ] **Separate gestures that look alike.** Nearby fingertip pinches and two-finger pinches can overlap. Earlier testing showed a keyboard gesture could trigger Alt+Tab. Give disruptive actions more distinct poses and consider a smaller default gesture set.
- [ ] **Explain missed gestures.** Show whether gestures are off, the wrong hand is assigned, the pose is still being held, or tracking has lost the hand. Use feedback the user can see without opening the camera preview.

## Improve first use and accessibility

- [ ] **Offer one-handed activation.** The hands-free wake sequence requires two fists followed by two open palms. Keep it available and explore an optional one-handed sequence that stays deliberate.
- [ ] **Show current hand assignments.** Cursor control and most shortcuts follow the main and second roles. The L poses use physical left for Backspace and physical right for Enter. Make that visible in the gesture guide after a swap.
- [ ] **Reduce fatigue during repeated use.** Test how long users can comfortably hold their hands in frame or repeat pinches. Tune common gestures around short, relaxed movements.
- [ ] **Simplify setup.** Package the app and provide a first-run flow for camera selection, calibration, and trying a few basic gestures.

## Prepare for wider testing

- [ ] **Review administrator access.** Elevation fixed input on the Windows on-screen keyboard. Check which features need it and whether ordinary use can run with standard permissions.
- [ ] **Separate the camera shortcut from debug recording.** Let users enable the Camera & log gesture independently of saving debug images.
- [ ] **Split responsibilities in the main file.** Pull camera capture, gesture recognition, Windows input, and preview UI into focused modules as related code changes.
- [ ] **Test with new users and real cameras.** Keep simulated regression tests for timing and logic. Add hands-on sessions across different lighting, cameras, and hand positions to check recognition and ease of use.
