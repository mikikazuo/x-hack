import random
import re
import time
from datetime import datetime, timedelta, timezone
from enum import Enum
from urllib.parse import urlparse
import sys
import argparse

import pandas as pd
from pandas.errors import EmptyDataError
from selenium import webdriver
from selenium.common import (
    TimeoutException,
    ElementClickInterceptedException,
    StaleElementReferenceException,
    NoSuchElementException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from selenium_stealth import stealth

# https://twitter.com/account/access　のURLに飛ばされた　BOTチェックで
# 取得回数:64 検索ワード：競馬　アウト   取得回数:50


class BotMode(Enum):
    KEIBA = "keiba"  # 競馬
    FITNESS_JP = "goutraining-jp"  # フィットネス（日本語版）
    FITNESS_EN = "goutraining-eng"  # フィットネス（英語版）
    RICE = "rice"  # 米刻
    ANIPATH = "anipath"  # 米刻

    @property
    def folder(self):
        return self.value

    @property
    def csv_name(self):
        return f"{self.value}.csv"


# デフォルト実行モード（引数未指定時に適用）
DEFAULT_MODE = BotMode.KEIBA


# 事前にuse-data-dirを作ること
# ```bash
# & "C:/Program Files/Google/Chrome\Application\chrome.exe" --user-data-dir="[user_data_dir]"
# ```
# 取得回数 30ぐらいならセーフか？
def init_driver(target_mode: BotMode = DEFAULT_MODE):
    """
    Chrome WebDriverの初期化
    :param target_mode: 起動対象のBotMode
    :return: 初期化済みのWebDriverインスタンス
    """
    # ツイートが動的読込のためヘッドレスモードは不可
    options = webdriver.ChromeOptions()
    # 絶対パス指定
    login_data_path = (
        r"C:\Users\boost\Documents\PrivateSourceTree\selenium-login"
        + "\\"
        + target_mode.folder
    )
    options.add_argument("--user-data-dir=" + login_data_path)
    # 画像を無効化
    options.add_argument("--disable-images")
    # プラグイン（動画再生など）を無効化
    options.add_argument("--disable-plugins")
    # 必要に応じて他のメディアをブロック
    options.add_argument("--disable-plugins-discovery")
    return webdriver.Chrome(options=options)


class TempXPath:
    def __init__(self, article):
        self.article = article

    def element_temp(self, value, attribute="class", tag="div", max_retries=3):
        """
        [コツ]find_elementを２連結する場合は、２段階目で１つ下の階層のタグ(div//)を挟むことが必要
        :param value: 属性値
        :param attribute: 属性名
        :param tag タグ名
        :param max_retries: リトライ最大回数
        :return:
        """
        for attempt in range(max_retries):
            try:
                return self.article.find_element(
                    By.XPATH, f".//{tag}[@{attribute}='{value}']"
                )
            except (StaleElementReferenceException, NoSuchElementException) as e:
                if attempt == max_retries - 1:
                    raise
                time.sleep(0.5)

    def element_contain_temp(self, value, attribute="class", tag="div", max_retries=3):
        for attempt in range(max_retries):
            try:
                return self.article.find_element(
                    By.XPATH, f".//{tag}[contains(@{attribute},'{value}')]"
                )
            except (StaleElementReferenceException, NoSuchElementException) as e:
                if attempt == max_retries - 1:
                    raise
                time.sleep(0.5)

    def elements_temp(self, value, attribute="class", tag="div", max_retries=3):
        for attempt in range(max_retries):
            try:
                return self.article.find_elements(
                    By.XPATH, f".//{tag}[@{attribute}='{value}']"
                )
            except (StaleElementReferenceException, NoSuchElementException) as e:
                if attempt == max_retries - 1:
                    raise
                time.sleep(0.5)

    def elements_contain_temp(self, value, attribute="class", tag="div", max_retries=3):
        for attempt in range(max_retries):
            try:
                return self.article.find_elements(
                    By.XPATH, f".//{tag}[contains(@{attribute},'{value}')]"
                )
            except (StaleElementReferenceException, NoSuchElementException) as e:
                if attempt == max_retries - 1:
                    raise
                time.sleep(0.5)


class Data:
    """
    有用そうなスクレイピング情報
    """

    def __init__(self):
        # TODO 検索ワード
        # self.search_word = Bot.search_words
        self.user_name: str | None = None
        self.user_id: str | None = None
        self.tweet_id: str | None = None
        self.is_blue_user = False
        self.user_profile: str | None = None
        self.user_profile_length: int | None = None
        self.interval_from_user_join: int | None = None
        self.user_follow_num: int | None = None
        self.user_follower_num: int | None = None
        self.is_reply = False
        self.text: str | None = None
        self.text_length: int | None = None
        self.text_hashtag_num: int | None = None
        self.img_sum: int | None = None
        self.is_twitter_card = False
        self.is_quote = False
        self.reply_sum: int = 0
        self.retweet_sum: int = 0
        self.nice_sum: int = 0
        self.impression_sum: int = 0
        self.interval_from_action: int | None = None
        # TODO csvへの登録と参照、一定回数越えでアクション対象外にする戦略
        self.action_sum: int = 1
        # TODO 明示・暗黙的な更新
        self.is_follow = False
        self.is_follower = False


class Bot:
    def __init__(self, bot_mode: BotMode = DEFAULT_MODE):
        self.mode = bot_mode
        # モードに基づいて設定を初期化
        if self.mode == BotMode.FITNESS_JP:
            # フィットネス（日本語版）
            self.special_words = [
                "アニメ",
                "筋トレ",
                "トレーニング",
                "ダイエット",
            ]
            # 検索ワード
            self.search_words = [
                *self.special_words,
                "エニタイム",
                "チョコザップ",
                "ダンベル何キロ持てる",
                "宅トレ",
                "ワークアウト",
                *self.special_words,
                "家トレ",
                "ゴールドジム",
                "フィットネス",
                "自重トレーニング",
                "ボディメイク",
                "朝トレ",
                "自重トレ",
                *self.special_words,
            ]
        elif self.mode == BotMode.FITNESS_EN:
            # フィットネス（英語版）
            self.special_words = [
                "anime",
                "workout",
                "fitness",
                "exercise",
                "diet",
                "training",
                "health",
            ]
            self.search_words = [
                *self.special_words,
                *self.special_words,
                *self.special_words,
                *self.special_words,
            ]
        elif self.mode == BotMode.KEIBA:
            # 競馬モード
            self.special_words = [
                "競馬",
                "パチンコ",
                "競艇",
                "競輪",
                "ボートレース",
            ]
            # 検索ワード
            self.search_words = [
                *self.special_words,
                "阪神ＪＦ",
                "騎手",
                "単勝",
                "複勝",
                "馬連",
                *self.special_words,
                "馬単",
                "3連単",
                "3連複",
                "三連単",
                "三連複",
                "穴馬",
                *self.special_words,
            ]

        elif self.mode == BotMode.RICE:
            self.special_words = [
                "ダイエット",
                "diet",
                "お米",
                "rice",
                "food"
            ]
            self.search_words = [
                *self.special_words,
                "healthy",
                "土鍋",
                "コシヒカリ",
                "自炊",
                *self.special_words,
                "節約"
                "キャンプ"
                "japanese food",
                *self.special_words,
                "cook",
                "sushi",
                "onigiri",
                "health"

            ]
        elif self.mode == BotMode.ANIPATH:
            self.special_words = [
                "アニメ",
                "鬼滅",
                "anime",
                "聖地巡礼",
                "聖地",
            ]
            self.search_words = [
                "これ描いて死ね",
                "君の名は",
                *self.special_words,
                *self.special_words,
                *self.special_words,
            ]

        self.csv_name = self.mode.csv_name

        # TODO フォローも合わせて行うかどうか、フォロワー比率を高めたいのでなるべく使わない
        self.follow_mode = False

        # 許容フォロワー最大比率
        self.user_follower_ratio = 3

        # いいね最大数
        self.nice_max = 30
        # 累計のいいね回数
        self.clicked_nice_sum = 0
        # １単語ごとのいいね回数
        self.clicked_nice_sum_word = 0
        # いいね上限到達フラグ
        self.limit_reached = False

        self.dt: Data | None = None
        self.driver = init_driver(self.mode)

        stealth(
            self.driver,
            languages=["ja-JP", "ja", "en-US", "en"],
            vendor="Google Inc.",
            platform="Win32",
            webgl_vendor="Intel Inc.",
            renderer="Intel Iris OpenGL Engine",
            fix_hairline=True,
        )

        # プロフィール表示用の新しいタブを作成する
        # self.driver.execute_script("window.open()")
        try:
            self.user_list = (
                pd.read_csv(self.csv_name, header=None)[0].to_numpy().tolist()
            )
        except EmptyDataError:
            self.user_list = []

    def driver_wait(self, target, value):
        """
        要素表示までの待機
        """
        WebDriverWait(self.driver, 20).until(
            EC.presence_of_element_located((target, value))
        )

    def save_csv(self):
        """
        ユーザ名リスト追加 & csv保存
        """
        self.user_list.append(self.dt.user_id)
        pd.Series([self.dt.user_id]).to_csv(
            self.csv_name, mode="a", header=False, index=False
        )

    def profile_check(self, dt_now):
        """
        フォロー＆フォロワー数の確認、フォロー操作
        :param dt_now: 現時刻
        :return: エラー時にTrue
        """
        # 新しいタブでURLアクセス
        self.driver.get(f"https://twitter.com/{self.dt.user_id}")
        try:
            self.driver_wait(By.XPATH, "//span[@data-testid='UserJoinDate']")
        except TimeoutException:  # 再読み込みボタンが表示されている状態
            print("プロフィールが読み込めないためスキップ")
            return True

        if self.driver.find_elements(
            By.XPATH, "//div[@data-testid='userFollowIndicator']"
        ):
            print("フォロワーのためスキップ")
            self.dt.is_follower = True
            self.save_csv()
            return True

        def change_unit(text):
            """単位の統一"""
            changed_text = text
            for word, unit in {"万": 10000, "億": 100000000}.items():
                if word in text:
                    return int(float(changed_text.replace(word, "")) * unit)
            return int(changed_text.replace(",", ""))

        follow_follower_num = self.driver.find_elements(
            By.XPATH,
            "//span[@class='css-901oao css-16my406 r-1nao33i r-1tl8opc r-1b43r93 r-b88u0q r-1cwl3u0 r-bcqeeo r-qvutc0']",
        )
        self.dt.user_follow_num = change_unit(follow_follower_num[0].text)
        self.dt.user_follower_num = change_unit(follow_follower_num[1].text)

        if (
            self.dt.user_follow_num == 0
            or self.dt.user_follower_num / self.dt.user_follow_num
            > self.user_follower_ratio
        ):
            # print('フォロワー比率が高いためスキップ')
            self.save_csv()
            return True

        # プロフィール記載がない場合は要素が見つからない
        user_profile = self.driver.find_elements(
            By.XPATH, "//div[@data-testid='UserDescription']"
        )
        if user_profile:
            self.dt.user_profile = user_profile[0].text
            self.dt.user_profile_length = len(self.dt.user_profile.replace("\n", ""))
        else:
            self.dt.user_profile = ""
            self.dt.user_profile_length = 0
        user_join = datetime.strptime(
            self.driver.find_element(
                By.XPATH, f"//span[@data-testid='UserJoinDate']"
            ).text,
            "%Y年%m月からTwitterを利用しています",
        )
        # 月数差分
        self.dt.interval_from_user_join = (
            (dt_now.year - user_join.year) * 12 + dt_now.month - user_join.month
        )
        return False

    def start_scroll(self, search_word: str = ""):
        """
        ツイート一覧のスクロールといいね処理を実行する
        :param search_word: 現在の検索ワード
        :return: 連続スキップされず処理が行われた場合True、早期終了時False
        """
        skip_cnt = -1
        skip_flag = True
        for scroll_idx in range(30):
            dt_now = datetime.now(timezone(timedelta(hours=9)))
            # この時点でBOT検証ページに飛ばされてタイムオーバーエラー
            try:
                self.driver_wait(By.TAG_NAME, "article")
            except TimeoutException:
                print("タイムアウトエラー、スキップ")
                return False
            skip_cnt += 1 if skip_flag else 0
            if skip_cnt > 5:
                print(
                    f"取得回数:{scroll_idx},単語毎のいいね：{self.clicked_nice_sum_word},いいね総数：{self.clicked_nice_sum}"
                )
                return False
            skip_flag = True
            for article in self.driver.find_elements(By.XPATH, "//article"):
                try:
                    self.driver.execute_script(
                        'arguments[0].scrollIntoView({behavior: "smooth", block: "center"});',
                        article,
                    )
                except:  # 広告が大きすぎるなど
                    # print("スクロール範囲外")
                    continue
                temp = TempXPath(article)
                time.sleep(1)
                try:
                    if temp.elements_contain_temp(
                        "css-18t94o4 css-1dbjc4n r-l5o3uw r-42olwf r-sdzlij r-1phboty r-rs99b7 r-2yi16"
                    ):  # 新しいツイートを読み込めていない test
                        print(
                            "API制限中", f'時刻:{dt_now.strftime("%Y/%m/%d %H:%M:%S")}'
                        )
                        raise Exception
                except StaleElementReferenceException:
                    print("謎エラースキップ(css-18t94o4)")
                    continue
                # 新UI（XDSレイアウト）かどうかをいいねボタンのコンテナ属性で判別
                try:
                    is_new_ui = (
                        len(
                            article.find_elements(
                                By.XPATH, ".//*[@data-engagement-action='like']"
                            )
                        )
                        > 0
                    )
                except StaleElementReferenceException:
                    print("謎エラースキップ(UI判別)")
                    continue
                try:
                    # 下部のリアクション数情報、いいね済かどうかの情報も入っている
                    # 新UIではリアクション0件時にaria-labelが未設定(None)になるため空文字へフォールバックする
                    if is_new_ui:
                        group_elements = article.find_elements(
                            By.XPATH,
                            ".//div[@role='group' and substring(@id, string-length(@id) - 6) = '-counts']",
                        )
                        if not group_elements:
                            group_elements = article.find_elements(
                                By.XPATH, ".//div[contains(@role,'group')]"
                            )
                        group_aria_label = (
                            (group_elements[0].get_attribute("aria-label") or "")
                            if group_elements
                            else ""
                        )
                    else:
                        group_aria_label = (
                            temp.element_contain_temp("group", "role").get_attribute(
                                "aria-label"
                            )
                            or ""
                        )
                    bottom_info_list = (
                        re.split(r"[、,]\s*", group_aria_label)
                        if group_aria_label
                        else []
                    )
                except Exception as e:
                    print(f"謎エラースキップ(bottom_info_list): {type(e).__name__}")
                    continue
                if "いいね済み" in bottom_info_list or "Liked" in bottom_info_list:
                    # print("いいね済みスキップ")
                    continue
                if is_new_ui:
                    # 新UIではいいねボタンのaria-pressed属性でいいね済みかを判定する
                    try:
                        like_btn_check = article.find_elements(
                            By.XPATH, ".//div[@data-engagement-action='like']//button"
                        )
                        if (
                            like_btn_check
                            and like_btn_check[0].get_attribute("aria-pressed")
                            == "true"
                        ):
                            # print("いいね済みスキップ")
                            continue
                    except StaleElementReferenceException:
                        print("謎エラースキップ(新UIいいね済み判定)")
                        continue
                try:
                    # 広告を弾くのに利用(広告は投稿時間の記載がない) ＆ その他、ツイートid・ツイート時間情報が入っている
                    # クラス名は言語設定やアップデートで変わるため、構造的な属性で特定する
                    if is_new_ui:
                        # 新UIではプロモーション要素があれば広告としてスキップし、-timeリンクからURLを取得する
                        if article.find_elements(
                            By.XPATH,
                            ".//*[substring(@id, string-length(@id) - 8) = '-promoted']",
                        ):
                            continue
                        multi_info = temp.article.find_elements(
                            By.XPATH,
                            ".//a[contains(@href, '/status/') and substring(@id, string-length(@id) - 4) = '-time']",
                        )
                    else:
                        multi_info = temp.article.find_elements(
                            By.XPATH,
                            ".//a[contains(@href, '/status/') and @aria-label and @dir='ltr']",
                        )
                except StaleElementReferenceException:
                    print("謎エラースキップ(multi_info)")
                    continue
                if not multi_info:
                    print("情報参照エラー")
                    continue
                multi_info = multi_info[0]

                self.dt = Data()

                try:
                    if is_new_ui:
                        text_elements = article.find_elements(
                            By.XPATH,
                            ".//span[substring(@id, string-length(@id) - 4) = '-text']",
                        )
                    else:
                        text_elements = temp.elements_temp("tweetText", "data-testid")
                except StaleElementReferenceException:
                    print("謎エラースキップ(text_elements)")
                    continue
                if not text_elements:  # 本文がなく画像だけのパターンもあるため弾く
                    # print("本文がなくスキップ")
                    continue
                # 本文
                try:
                    self.dt.text = text_elements[0].text
                except StaleElementReferenceException:
                    print("謎エラースキップ(self.dt.text)")
                    continue
                if (
                    search_word and search_word not in self.dt.text
                ):  # ユーザ名だけに引っかかるパターンは弾く
                    # print('ユーザ名のみに引っかかったためスキップ')
                    continue
                self.dt.text_length = len(self.dt.text.replace("\n", ""))
                # 本文中のハッシュタグの個数
                self.dt.text_hashtag_num = self.dt.text.count("#")

                try:
                    # 使わないためコメントアウト（クラス名が定期的に変わっている）
                    # self.dt.user_name = temp.element_temp(
                    #     'css-1rynq56 r-dnmrzs r-1udh08x r-3s2u2q r-bcqeeo r-qvutc0 r-37j5jr r-a023e6 r-rjixqe r-16dba41 r-18u37iz r-1wvb978').text
                    tweet_url = urlparse(multi_info.get_attribute("href")).path.split(
                        "/"
                    )
                except StaleElementReferenceException:
                    print("謎エラースキップ(self.dt.user_name)")
                    continue
                self.dt.user_id = tweet_url[1]
                self.dt.tweet_id = tweet_url[-1]
                try:
                    if temp.elements_temp(
                        "css-1dbjc4n r-o52ifk"
                    ):  # 新しいツイートを読み込めていない
                        print(
                            "API制限中", f'時刻:{dt_now.strftime("%Y/%m/%d %H:%M:%S")}'
                        )
                        raise Exception
                except StaleElementReferenceException:
                    print("謎エラースキップ(temp.elements_temp)")
                    continue
                if (
                    self.dt.user_id in self.user_list
                ):  # いいねしたことのあるユーザを弾く
                    # print("いいね済みユーザのためスキップ")
                    continue

                # 新しいタブに切り替える　アクセス制限数節約のためコメントアウト
                # self.driver.switch_to.window(self.driver.window_handles[1])
                # if self.profile_check(dt_now):
                #     # 前のタブに切り替え
                #     self.driver.switch_to.window(self.driver.window_handles[0])
                #     continue
                # self.driver.switch_to.window(self.driver.window_handles[0])

                # 引用のマークも含まれてしまっていたのでnot containsで弾いた
                # 最後のsvgタグで取得できなかったため、rect関数で領域をチェック方式にした

                # 使わないためコメントアウト（クラス名が定期的に変わっている）
                # 引用領域
                # quote_class_value = 'css-175oi2r r-adacv r-1udh08x r-1kqtdi0 r-1867qdf r-rs99b7 r-o7ynqc r-6416eg r-1ny4l3l r-1loqt21'
                # try:
                #     self.dt.is_blue_user = temp.article.find_element(By.XPATH,
                #                                                      f"div//a[not(contains(@class,'{quote_class_value}'))]//div[@class='css-1rynq56 r-bcqeeo r-qvutc0 r-1tl8opc r-a023e6 r-rjixqe r-16dba41 r-xoduu5 r-18u37iz r-1q142lx']/span").rect[
                #                                'height'] != 0
                # except StaleElementReferenceException:
                #     print("原因不明のたまに起きるエラーが発生")
                #     continue
                if is_new_ui:
                    # 新UIではid末尾が-replyの要素の有無で返信ツイートを判定する
                    try:
                        reply_elements = article.find_elements(
                            By.XPATH,
                            ".//*[substring(@id, string-length(@id) - 5) = '-reply']",
                        )
                        self.dt.is_reply = bool(
                            reply_elements and reply_elements[0].text.strip()
                        )
                    except StaleElementReferenceException:
                        print("謎エラースキップ(新UI返信判定)")
                        continue
                else:
                    temp_text = temp.element_temp(
                        "css-g5y9jx r-1iusvr4 r-16y2uox r-1777fci r-kzbkwu"
                    ).text
                    self.dt.is_reply = (
                        "返信先" in temp_text or "Replying" in temp_text
                    )
                if self.dt.is_reply:  # 返信ツイートを弾く
                    # print("返信ツイートのためスキップ")
                    continue

                if is_new_ui:
                    attachments = article.find_elements(
                        By.XPATH,
                        ".//*[substring(@id, string-length(@id) - 11) = '-attachments']",
                    )
                    if attachments:
                        self.dt.img_sum = len(
                            attachments[0].find_elements(
                                By.XPATH, ".//img[not(@alt='Card image')]"
                            )
                        )
                        self.dt.is_twitter_card = (
                            len(
                                attachments[0].find_elements(
                                    By.XPATH, ".//a[@target='_blank']"
                                )
                            )
                            > 0
                        )
                    else:
                        self.dt.img_sum = 0
                        self.dt.is_twitter_card = False
                else:
                    self.dt.img_sum = len(temp.elements_temp("画像", "aria-label"))
                    self.dt.is_twitter_card = (
                        len(
                            temp.elements_temp(
                                "css-1dbjc4n r-1igl3o0 r-pm2fo r-zmljjp r-rull8r r-qklmqi r-1adg3ll"
                            )
                        )
                        > 0
                    )
                # 使わないためコメントアウト（クラス名が定期的に変わっている）
                # self.dt.is_quote = len(temp.elements_temp(quote_class_value)) > 0

                for info in bottom_info_list:
                    info_split = info.split()
                    if not info_split:
                        continue
                    try:
                        count_val = int(info_split[0].replace(",", ""))
                    except ValueError:
                        continue
                    if (
                        "件の返信" in info_split
                        or "reply" in info_split
                        or "replies" in info_split
                    ):
                        self.dt.reply_sum = count_val
                    elif (
                        "件のリツイート" in info_split
                        or "repost" in info_split
                        or "reposts" in info_split
                    ):
                        self.dt.retweet_sum = count_val
                    elif (
                        "件のいいね" in info_split
                        or "like" in info_split
                        or "likes" in info_split
                    ):
                        self.dt.nice_sum = count_val
                    elif (
                        "件の表示" in info_split
                        or "view" in info_split
                        or "views" in info_split
                    ):
                        self.dt.impression_sum = count_val

                # ツイート時間といいねした時間の秒差分取得
                # 英語対応が必要なためコメントアウト
                # interval_from_action = multi_info.get_attribute("aria-label")
                # is_below_hour = False
                # if '現在' in interval_from_action:
                #     self.dt.interval_from_action = 0
                #     is_below_hour = True
                # else:
                #     # 差分が時間単位以下の場合
                #     for word, unit in {'秒': 1, '分': 60, '時間': 3600}.items():
                #         if word in interval_from_action:
                #             self.dt.interval_from_action = int(interval_from_action.split()[0]) * unit
                #             is_below_hour = True
                #             break
                # # 差分が日数単位の場合
                # if not is_below_hour:
                #     print(interval_from_action)
                #     if '年' not in interval_from_action:
                #         interval_from_action = f'{dt_now.year}年{interval_from_action}'
                #     self.dt.interval_from_action = int(
                #         (dt_now - datetime.strptime(interval_from_action, '%Y年%m月%d日')).total_seconds())

                # いいねクリック操作（旧UI・新UIの両方を待機対象にする）
                self.driver_wait(
                    By.XPATH,
                    "//button[@data-testid='like'] | //div[@data-engagement-action='like']//button",
                )
                try:
                    if is_new_ui:
                        nice = article.find_element(
                            By.XPATH, ".//div[@data-engagement-action='like']//button"
                        )
                        if (
                            nice.get_attribute("disabled") is not None
                            or nice.get_attribute("aria-disabled") == "true"
                        ):
                            print("ブロックされているためスキップ")
                            continue
                        if nice.get_attribute("aria-pressed") == "true":
                            continue
                        nice.click()
                    else:
                        nice = temp.element_temp("like", "data-testid", "button")
                        # ボタンの色を取得して薄暗い色かどうかをチェック
                        color_div = nice.find_element(By.XPATH, ".//div[@dir='ltr']")
                        color_style = color_div.get_attribute("style")
                        # SVGのクラスでいいね件数を判定
                        svg = nice.find_element(By.TAG_NAME, "svg")
                        svg_classes = svg.get_attribute("class")
                        if "r-12c3ph5" in svg_classes:
                            print("ブロックされているのでスキップ")
                            continue
                        # XPathを使用して孫以降の要素をチェック
                        # descendant:: を使用することで、直接の子要素だけでなく、すべての子孫要素を検索
                        if (
                            len(
                                nice.find_elements(
                                    By.XPATH,
                                    f".//descendant::*[contains(@class, 'r-4qtqp9 r-yyyyoo r-dnmrzs r-bnwqim r-lrvibr r-m6rgpd r-1xvli5t r-1hdv0qi')]",
                                )
                            )
                            > 0
                        ):
                            nice.click()
                        else:
                            print("ブロックされているためスキップ")
                            continue
                except ElementClickInterceptedException:
                    print(
                        "プロフィールダイアログが表示されていいねできないためスキップ"
                    )
                    continue
                except (StaleElementReferenceException, NoSuchElementException):
                    print("要素参照エラーまたは要素未検出(いいねボタン)のためスキップ")
                    continue
                self.clicked_nice_sum_word += 1
                self.clicked_nice_sum += 1
                time.sleep(random.uniform(2, 5))
                # 統計値チェック: いいね総数が500を超えたら終了
                if self.clicked_nice_sum > 500:
                    print(
                        f"いいね総数が{self.clicked_nice_sum}を超えました。該当アカウントの処理を終了します。"
                    )
                    self.limit_reached = True
                    return False
                # 削除された場合のクラス名　'css-901oao css-16my406 r-1tl8opc r-bcqeeo r-qvutc0'
                # TODO ここでBOTチェックが入った　エラー　selenium.common.exceptions.StaleElementReferenceException
                if is_new_ui:
                    like_buttons_after = article.find_elements(
                        By.XPATH, ".//div[@data-engagement-action='like']//button"
                    )
                    if (
                        like_buttons_after
                        and like_buttons_after[0].get_attribute("aria-pressed")
                        != "true"
                    ):
                        print(
                            "API制限中", f'時刻:{dt_now.strftime("%Y/%m/%d %H:%M:%S")}'
                        )
                        raise Exception
                elif temp.elements_temp("like", "data-testid"):
                    print("API制限中", f'時刻:{dt_now.strftime("%Y/%m/%d %H:%M:%S")}')
                    raise Exception
                # BOT判定された場合、いいね強制解除と警告トーストが表示される
                toast_elements = self.driver.find_elements(
                    By.XPATH, f"//div[@data-testid='toast']"
                )
                if toast_elements:
                    toast_text = toast_elements[0].text
                    if (
                        "削除されました" in toast_text
                        or "deleted" in toast_text.lower()
                    ):
                        print("ポストが削除されているためスキップ")
                        continue
                    else:
                        print(
                            "API制限中", f'時刻:{dt_now.strftime("%Y/%m/%d %H:%M:%S")}'
                        )
                        raise Exception

                self.save_csv()
                skip_flag = False

            self.driver.execute_script(
                "window.scrollTo(0, document.body.scrollHeight);"
            )
            time.sleep(random.uniform(1, 3))
            if self.clicked_nice_sum_word > self.nice_max:
                print(
                    f"取得回数:{scroll_idx},単語毎のいいね：{self.clicked_nice_sum_word},いいね総数：{self.clicked_nice_sum}"
                )
                print(
                    "いいね数オーバー", f'時刻:{dt_now.strftime("%Y/%m/%d %H:%M:%S")}'
                )
                print("=============================================")
                self.clicked_nice_sum_word = 0
                return True
        return False


def run_bot(bot_mode: BotMode):
    """
    指定したBotModeのアカウントでBotを起動し、検索・いいね処理を実行する
    :param bot_mode: 起動対象のBotMode
    """
    print(f"=============================================")
    print(f"BotMode起動: {bot_mode.name} ({bot_mode.value})")
    print(f"=============================================")
    bot = None
    try:
        bot = Bot(bot_mode)
        for search_word in bot.search_words:
            if bot.limit_reached:
                print(
                    f"[{bot_mode.name}] いいね上限に達したため、検索ワードループを終了します。"
                )
                break
            print(f"---検索ワード：{search_word}---")
            bot.driver.get(
                f"https://twitter.com/search?q={search_word}&src=typed_query&f=live"
            )
            if bot.start_scroll(search_word):  # 連続スキップ(False)の場合、次の検索ワードに即移行する
                time.sleep(60 * 20)  # 15)
            if bot.limit_reached:
                print(
                    f"[{bot_mode.name}] いいね上限に達したため、検索ワードループを終了します。"
                )
                break
    except Exception as e:
        print(f"[{bot_mode.name}] エラーが発生しました: {e}")
    finally:
        if bot and bot.driver:
            print(f"[{bot_mode.name}] ブラウザを終了します。")
            try:
                bot.driver.quit()
            except Exception as e:
                print(f"[{bot_mode.name}] ブラウザ終了時にエラー: {e}")


def parse_args() -> argparse.Namespace:
    """
    コマンドライン引数を解析する
    :return: 解析された引数オブジェクト
    """
    mode_choices = list(
        dict.fromkeys([m.value for m in BotMode] + [m.name.lower() for m in BotMode])
    )
    parser = argparse.ArgumentParser(
        description="X(旧Twitter) 自動いいねBot (個別アカウント実行)"
    )
    parser.add_argument(
        "-m",
        "--mode",
        type=str,
        default=DEFAULT_MODE.value,
        choices=mode_choices,
        help=f"実行対象のBotModeを指定 (デフォルト: {DEFAULT_MODE.value}, 選択肢: {[m.value for m in BotMode]})",
    )
    return parser.parse_args()


def get_bot_mode(mode_str: str) -> BotMode:
    """
    文字列からBotModeを取得する
    :param mode_str: 指定されたモード名文字列（valueまたはname）
    :return: 対応するBotMode
    """
    normalized = mode_str.strip().lower()
    for m in BotMode:
        if m.value.lower() == normalized or m.name.lower() == normalized:
            return m
    raise ValueError(f"無効なBotModeです: {mode_str}")


if __name__ == "__main__":
    args = parse_args()
    target_mode = get_bot_mode(args.mode)
    run_bot(target_mode)
    print(f"\n[{target_mode.name}] BotModeの処理が完了しました。")
