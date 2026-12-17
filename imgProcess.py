import os, sys
import pytesseract, cv2, numpy
import win32con
import win32gui
import win32ui
import numpy as np
from PIL import Image
from dataclasses import dataclass


def _tesseract_exe():
    # Resolve relative to this module (or the PyInstaller bundle) so OCR works
    # from any working directory and inside the frozen app.
    base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, 'Tesseract-OCR', 'tesseract.exe')


pytesseract.pytesseract.tesseract_cmd = _tesseract_exe()

methods = ['cv2.TM_CCOEFF', 'cv2.TM_CCOEFF_NORMED', 'cv2.TM_CCORR',
           'cv2.TM_CCORR_NORMED', 'cv2.TM_SQDIFF', 'cv2.TM_SQDIFF_NORMED']


@dataclass
class rect:
    #this usually is used with cropImg
    topLeft: (0, 0)
    bottomRight: (0, 0)

def getImg(path):
    img = cv2.imread(path)
    return img
    pass

def getImgForTesseract(path):
    img = getImg(path)
    fixed_img = cv2.cvtColor(img,cv2.COLOR_BGR2RGB)
    return fixed_img

def convert2text(img):
    text = pytesseract.image_to_string(img)
    return text
    pass

def screenToclient(hwnd, Point):
    (x, y) = win32gui.ScreenToClient(hwnd, (Point[0], Point[1]))
    p = (x,y)
    return p

def cropImg(mainImg,region):
    #crop image
    cropped = mainImg[region.topLeft[1]:(region.bottomRight[1]+1), region.topLeft[0]:(region.bottomRight[0]+1)]
    return cropped


def captureWindow(hwnd):
    if hwnd == 0 or not win32gui.IsWindow(hwnd):
        return None

    wDC = 0
    dcObj = None
    cDC = None
    dataBitMap = None
    try:
        #get size and offset
        window_rect = win32gui.GetWindowRect(hwnd)
        w = window_rect[2] - window_rect[0]
        h = window_rect[3] - window_rect[1]

        border_pixels = 8
        titlebar_pixels = 30

        w = w - (border_pixels * 2)
        h = h - titlebar_pixels - border_pixels
        cropped_x = border_pixels
        cropped_y = titlebar_pixels

        if w <= 0 or h <= 0:
            return None

        #get the image of the window
        wDC = win32gui.GetWindowDC(hwnd)
        if wDC == 0:
            return None

        dcObj = win32ui.CreateDCFromHandle(wDC)
        cDC = dcObj.CreateCompatibleDC()
        dataBitMap = win32ui.CreateBitmap()
        dataBitMap.CreateCompatibleBitmap(dcObj, w, h)
        cDC.SelectObject(dataBitMap)
        cDC.BitBlt((0, 0), (w, h), dcObj, (cropped_x, cropped_y), win32con.SRCCOPY)

        # convert the raw data into a format opencv can read
        signedIntsArray = dataBitMap.GetBitmapBits(True)
        if signedIntsArray is None or len(signedIntsArray) == 0:
            return None

        img = np.frombuffer(signedIntsArray, dtype='uint8')
        img.shape = (h, w, 4)

        # drop the alpha channel, or cv.matchTemplate() will throw an error like:
        #   error: (-215:Assertion failed) (depth == CV_8U || depth == CV_32F) && type == _templ.type()
        #   && _img.dims() <= 2 in function 'cv::matchTemplate'
        img = img[...,:3]

        # make image C_CONTIGUOUS to avoid tuple/int conversion issues in some OpenCV paths.
        img = np.ascontiguousarray(img)
        return img
    except Exception:
        return None
    finally:
        if dcObj is not None:
            dcObj.DeleteDC()
        if cDC is not None:
            cDC.DeleteDC()
        if wDC != 0:
            win32gui.ReleaseDC(hwnd, wDC)
        if dataBitMap is not None:
            win32gui.DeleteObject(dataBitMap.GetHandle())
    pass


def findImgPoint(needle, haystack, tolerance=0.9, method=methods[1]):
    #find image and return the middle point of the image, return Point(0,0) if not found
    if needle is None or haystack is None:
        return (0, 0)

    top_left = None
    middlePoint = None
    result = (0, 0)
    toFind = cv2.cvtColor(needle, cv2.COLOR_BGR2GRAY)
    findIn = cv2.cvtColor(haystack, cv2.COLOR_BGR2GRAY)
    w, h = toFind.shape[::-1]
    matchMode = eval(method)
    res = cv2.matchTemplate(findIn, toFind, matchMode)
    min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(res)
    if method in [cv2.TM_SQDIFF, cv2.TM_SQDIFF_NORMED]:
        if min_val < tolerance:
            top_left = min_loc
    else:
        if max_val > tolerance:
            top_left = max_loc
    if top_left is not None:
        middlePoint = (top_left[0] + w / 2, top_left[1] + h / 2)
        result = (int(middlePoint[0]), int(middlePoint[1]))
    return result
    pass


def findImgPointMultiScale(needle, haystack, scales=None, tolerance=0.9, method=methods[1]):
    # Try matching the same template at multiple sizes to handle zoom animations.
    if needle is None or haystack is None:
        return (0, 0)

    if scales is None:
        scales = [0.9, 0.95, 1.0, 1.05, 1.1]

    h_hay, w_hay = haystack.shape[:2]
    for scale in scales:
        if scale <= 0:
            continue

        resized = cv2.resize(needle, (0, 0), fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
        h_need, w_need = resized.shape[:2]

        if h_need < 3 or w_need < 3:
            continue

        if h_need > h_hay or w_need > w_hay:
            continue

        p = findImgPoint(resized, haystack, tolerance=tolerance, method=method)
        if p != (0, 0):
            return p

    return (0, 0)



def OffsetPoint(baseLoc, x, y):
    a = (0,0)
    a = (baseLoc[0] + x, baseLoc[1] + y)
    return a