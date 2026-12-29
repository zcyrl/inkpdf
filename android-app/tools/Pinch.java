import android.os.SystemClock;
import android.view.InputDevice;
import android.view.InputEvent;
import android.view.MotionEvent;

/**
 * Two fingers on the screen, which Android's "input" command cannot do.
 * phone.py compiles this and runs it on the phone with app_process:
 *
 *     Pinch x y start end    fingers left and right of x, y; distances in pixels
 *
 * The first finger already moves a little before the second one lands, as real
 * ones do.
 */
public class Pinch {
    private static Object manager;
    private static final long down = SystemClock.uptimeMillis();

    private static void send(int action, float y, float... xs) throws Exception {
        MotionEvent.PointerProperties[] who = new MotionEvent.PointerProperties[xs.length];
        MotionEvent.PointerCoords[] where = new MotionEvent.PointerCoords[xs.length];
        for (int i = 0; i < xs.length; i++) {
            who[i] = new MotionEvent.PointerProperties();
            who[i].id = i;
            who[i].toolType = MotionEvent.TOOL_TYPE_FINGER;
            where[i] = new MotionEvent.PointerCoords();
            where[i].x = xs[i];
            where[i].y = y;
            where[i].pressure = 1;
            where[i].size = 1;
        }
        MotionEvent event = MotionEvent.obtain(down, SystemClock.uptimeMillis(), action, xs.length, who, where,
                0, 0, 1, 1, 0, 0, InputDevice.SOURCE_TOUCHSCREEN, 0);
        Object taken = manager.getClass().getMethod("injectInputEvent", InputEvent.class, int.class)
                .invoke(manager, event, 0);
        if (!Boolean.TRUE.equals(taken)) throw new IllegalStateException("Android refused the touch");
        Thread.sleep(16);
    }

    public static void main(String[] args) throws Exception {
        Class<?> type;
        try {
            type = Class.forName("android.hardware.input.InputManagerGlobal");
        } catch (ClassNotFoundException before14) {
            type = Class.forName("android.hardware.input.InputManager");
        }
        manager = type.getMethod("getInstance").invoke(null);
        float x = Float.parseFloat(args[0]), y = Float.parseFloat(args[1]);
        float start = Float.parseFloat(args[2]), end = Float.parseFloat(args[3]);
        int second = 1 << MotionEvent.ACTION_POINTER_INDEX_SHIFT;
        send(MotionEvent.ACTION_DOWN, y, x - start);
        for (int i = 1; i <= 4; i++) send(MotionEvent.ACTION_MOVE, y, x - start + 12 * i);
        send(MotionEvent.ACTION_POINTER_DOWN | second, y, x - start, x + start);
        for (int i = 1; i <= 25; i++) {
            float spread = start + (end - start) * i / 25;
            send(MotionEvent.ACTION_MOVE, y, x - spread, x + spread);
        }
        send(MotionEvent.ACTION_POINTER_UP | second, y, x - end, x + end);
        send(MotionEvent.ACTION_UP, y, x - end);
        System.out.println("pinched");
    }
}
