import pg8000
import threading
import time
import random

# 티켓 동시 예매

# --------------------------------------------------------------------------
# 1. DB 설정 (PostgreSQL / pg8000)
#    - 사용자 설정에 맞게 변경해주세요!
# --------------------------------------------------------------------------
DB_CONFIG = {
    "database": "postgres",
    "user": "postgres",  # <<< 사용자 이름으로 변경하세요
    "password": "1234",  # <<< 비밀번호로 변경하세요
    "host": "10.254.0.59",
    "port": 7433
}


# --------------------------------------------------------------------------
# 2. 유틸리티 함수
# --------------------------------------------------------------------------

def get_db_connection(isolation_level="READ COMMITTED"):
    """DB 연결을 설정합니다 (READ COMMITTED 사용)."""
    conn = None
    try:
        conn = pg8000.connect(**DB_CONFIG)
        # 좌석 예매의 안전성을 위해 기본적으로 READ COMMITTED를 사용합니다.
        with conn.cursor() as cur:
            cur.execute(f"SET TRANSACTION ISOLATION LEVEL {isolation_level}")
        return conn
    except Exception as e:
        # print(f"!!! DB 연결 오류: {e}")
        if conn: conn.close()
        return None


def execute_query(conn, query):
    """쿼리를 실행하고 결과를 반환합니다."""
    if conn is None: return None
    try:
        with conn.cursor() as cur:
            cur.execute(query)
            return cur.fetchall() if cur.description else None
    except Exception as e:
        # 락 경합으로 인한 타임아웃 등 오류 발생 시 롤백
        conn.rollback()
        return f"ERROR: {e}"


def setup_db(reserved_count):
    """테이블 초기화 및 좌석 설정 (단 1개의 좌석만 남도록 설정)."""
    conn = None
    try:
        conn = get_db_connection()
        if conn is None: return

        execute_query(conn, "DROP TABLE IF EXISTS seats;")
        # 좌석 테이블: seat_id와 예약 여부(is_reserved)
        execute_query(conn, "CREATE TABLE seats (seat_id INT PRIMARY KEY, is_reserved BOOLEAN DEFAULT FALSE);")

        total_seats = 5  # 전체 좌석은 5개
        for i in range(1, total_seats + 1):
            is_res = 'TRUE' if i <= reserved_count else 'FALSE'
            execute_query(conn, f"INSERT INTO seats (seat_id, is_reserved) VALUES ({i}, {is_res});")

        conn.commit()
        print(f"[DB SETUP] 좌석이 초기화되었습니다. 예약 가능한 좌석: {total_seats - reserved_count}개")
        return True
    except Exception as e:
        print(f"!!! DB 설정 오류: {e}")
        return False
    finally:
        if conn: conn.close()


# --------------------------------------------------------------------------
# 3. 예매 트랜잭션 함수 (핵심 동시성 제어 로직)
# --------------------------------------------------------------------------

def reserve_seat_transaction(user_id):
    """
    하나의 트랜잭션 안에서 좌석을 예매합니다.
    - SELECT FOR UPDATE를 사용하여 초과 판매를 방지합니다.
    """
    conn = get_db_connection("READ COMMITTED")  # READ COMMITTED 격리 수준
    if conn is None: return f"User {user_id} - 연결 실패"

    result_message = ""

    try:
        # 1. 예매 가능한 좌석을 찾고, 즉시 **행 단위 락**을 걸어 다른 트랜잭션의 접근을 차단합니다.
        #    -> 이 시점에 다른 트랜잭션이 동일한 행을 조회하면 락이 해제될 때까지 대기합니다.
        query_select = "SELECT seat_id FROM seats WHERE is_reserved = FALSE ORDER BY seat_id LIMIT 1 FOR UPDATE"
        available_seats = execute_query(conn, query_select)

        # 인위적인 지연: 트랜잭션 경합을 유도하기 위해 잠시 대기합니다.
        time.sleep(random.uniform(0.1, 0.3))

        if available_seats and len(available_seats) > 0:
            seat_id = available_seats[0][0]

            # 2. 좌석 상태 재확인 (불필요하지만 안전성 향상)
            check_reserved = execute_query(conn, f"SELECT is_reserved FROM seats WHERE seat_id = {seat_id}")
            if check_reserved[0][0] == False:

                # 3. 좌석 상태 업데이트
                query_update = f"UPDATE seats SET is_reserved = TRUE WHERE seat_id = {seat_id}"
                execute_query(conn, query_update)

                # 4. 트랜잭션 커밋 (락 해제)
                conn.commit()
                result_message = f"User {user_id} - ✅ 예매 성공 (좌석 ID: {seat_id})"
            else:
                # 락을 잡았지만, 혹시 모를 상황에 대비한 롤백 (여기까지 오는 경우는 거의 없음)
                conn.rollback()
                result_message = f"User {user_id} - ❌ 예매 실패 (락 획득 후 이미 예약됨)"
        else:
            # 좌석이 없으므로 롤백
            conn.rollback()
            result_message = f"User {user_id} - ❌ 예매 실패 (남은 좌석 없음)"

    except Exception as e:
        # 락 대기 타임아웃 등 예외 발생 시 롤백
        conn.rollback()
        result_message = f"User {user_id} - ❌ 예매 실패 (시스템 오류 또는 락 충돌: {e})"
    finally:
        if conn: conn.close()
        print(result_message)
        return result_message


# --------------------------------------------------------------------------
# 4. 동시 실행 환경 구성
# --------------------------------------------------------------------------

def run_concurrent_reservation():
    # 단 하나의 좌석만 남도록 설정 (reserved_count=4)
    if not setup_db(reserved_count=4):
        return

    print("\n--- 동시 예매 시도 (좌석 1개 남음) ---")

    # 두 사용자(트랜잭션) 생성
    t_user1 = threading.Thread(target=reserve_seat_transaction, args=(101,))
    t_user2 = threading.Thread(target=reserve_seat_transaction, args=(102,))

    start_time = time.time()

    # 두 트랜잭션을 동시에 시작
    t_user1.start()
    t_user2.start()

    # 완료 대기
    t_user1.join()
    t_user2.join()

    end_time = time.time()

    # 5. 결과 관찰 및 최종 상태 확인

    # 최종 좌석 상태 확인
    conn_final = get_db_connection()
    final_state = execute_query(conn_final, "SELECT seat_id, is_reserved FROM seats ORDER BY seat_id")
    conn_final.close()

    successful_reservations = sum(1 for _, is_reserved in final_state if is_reserved)

    print("\n============================================================")
    print(f"총 소요 시간: {end_time - start_time:.3f}초")
    print(f"최종 예약된 좌석 수: {successful_reservations}개")
    print("최종 좌석 상태 (True=예약됨):")
    for seat_id, is_reserved in final_state:
        print(f"  - 좌석 {seat_id}: {is_reserved}")

    # 요구사항 만족 여부 검증
    if successful_reservations == 5:
        print("\n✅ 성공! 요구사항 만족: 두 명의 동시 시도에도 **정확히 한 명만 성공**했습니다.")
    else:
        print("\n❌ 실패! 예약된 좌석 수가 예상과 다릅니다. (초과 판매 발생 가능성)")
    print("============================================================")


if __name__ == '__main__':
    run_concurrent_reservation()