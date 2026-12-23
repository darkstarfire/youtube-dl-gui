"""Contains test cases for the DownloadList object."""

import os.path
import sys
import unittest
from unittest import mock

PATH = os.path.realpath(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(PATH)))

from youtube_dl_gui.models import DownloadList, DownloadState, synchronized


class TestInit(unittest.TestCase):

    """Test case for the DownloadList init."""

    def test_init(self):
        mocks = [mock.Mock(object_id=0), mock.Mock(object_id=1)]

        dlist = DownloadList(mocks)  # type: ignore
        self.assertEqual(dlist._items_list, [0, 1])
        self.assertEqual(dlist._items_dict, {0: mocks[0], 1: mocks[1]})

    def test_init_empty(self):
        dlist = DownloadList()
        self.assertEqual(dlist._items_list, [])
        self.assertEqual(dlist._items_dict, {})

    def test_init_invalid_args(self):
        self.assertRaises(AssertionError, DownloadList, {})
        self.assertRaises(AssertionError, DownloadList, ())
        self.assertRaises(AssertionError, DownloadList, False)


class TestInsert(unittest.TestCase):

    """Test case for the DownloadList insert method."""

    def test_insert(self):
        mock_ditem = mock.Mock(object_id=0)

        dlist = DownloadList()
        dlist.insert(mock_ditem)

        self.assertEqual(dlist._items_list, [0])
        self.assertEqual(dlist._items_dict, {0: mock_ditem})


class TestMoveBefore(unittest.TestCase):

    """Test case for the DownloadList move_before method."""

    def test_move_before(self):
        for selection, target, expected in (
            ((3,), 0, [3, 0, 1, 2, 4]),
            ((0,), 3, [1, 2, 0, 3, 4]),
            ((0,), None, [1, 2, 3, 4, 0]),
            ((3, 1), 0, [1, 3, 0, 2, 4]),
            ((0, 4), 2, [1, 0, 4, 2, 3]),
            # The target is moving, or it does not exist any more
            ((1, 2), 1, [0, 1, 2, 3, 4]),
            ((0, 2), 2, [1, 0, 2, 3, 4]),
            ((0,), 99, [1, 2, 3, 4, 0]),
            ((99,), 0, [0, 1, 2, 3, 4]),
        ):
            with self.subTest(selection=selection, target=target):
                dlist = DownloadList([mock.Mock(object_id=i) for i in range(5)])
                changed = dlist.move_before(selection, target)
                self.assertEqual(dlist._items_list, expected)
                self.assertEqual(changed, expected != [0, 1, 2, 3, 4])


class TestRemove(unittest.TestCase):

    """Test case for the DownloadList remove method."""

    def setUp(self):
        self.mocks = [
            mock.Mock(object_id=0, state=DownloadState.QUEUED),
            mock.Mock(object_id=1, state=DownloadState.QUEUED),
            mock.Mock(object_id=2, state=DownloadState.QUEUED),
        ]
        self.dlist = DownloadList(self.mocks)  # type: ignore

    def test_remove(self):
        self.assertTrue(self.dlist.remove(1))

        self.assertEqual(self.dlist._items_list, [0, 2])
        self.assertEqual(self.dlist._items_dict, {0: self.mocks[0], 2: self.mocks[2]})

    def test_remove_not_exist(self):
        self.assertRaises(KeyError, self.dlist.remove, 3)

    def test_remove_active(self):
        self.mocks[1].state = DownloadState.DOWNLOADING

        self.assertFalse(self.dlist.remove(1))
        self.assertEqual(self.dlist._items_list, [0, 1, 2])
        self.assertEqual(
            self.dlist._items_dict,
            {0: self.mocks[0], 1: self.mocks[1], 2: self.mocks[2]},
        )


class TestFetchNext(unittest.TestCase):

    """Test case for the DownloadList fetch_next method."""

    def test_fetch_next(self):
        items_count = 3

        mocks = [
            mock.Mock(object_id=i, state=DownloadState.QUEUED)
            for i in range(items_count)
        ]

        dlist = DownloadList(mocks)  # type: ignore

        for i in range(items_count):
            self.assertEqual(dlist.fetch_next(), mocks[i])
            mocks[i].state = DownloadState.DOWNLOADING

        self.assertIsNone(dlist.fetch_next())

        for i in range(items_count):
            mocks[i].state = DownloadState.COMPLETED

        self.assertIsNone(dlist.fetch_next())

        mocks[1].state = DownloadState.QUEUED  # Re-queue item
        self.assertEqual(dlist.fetch_next(), mocks[1])

    def test_fetch_next_empty_list(self):
        dlist = DownloadList()
        self.assertIsNone(dlist.fetch_next())


class TestMoveUp(unittest.TestCase):

    """Test case for the DownloadList move_up method."""

    def setUp(self):
        mocks = [mock.Mock(object_id=i, state=DownloadState.QUEUED) for i in range(3)]
        self.dlist = DownloadList(mocks)  # type: ignore

    def test_move_up(self):
        self.assertTrue(self.dlist.move_up(1))
        self.assertEqual(self.dlist._items_list, [1, 0, 2])

    def test_move_up_already_on_top(self):
        self.assertFalse(self.dlist.move_up(0))
        self.assertEqual(self.dlist._items_list, [0, 1, 2])

    def test_move_up_not_exist(self):
        self.assertRaises(ValueError, self.dlist.move_up, 666)


class TestMoveDown(unittest.TestCase):

    """Test case for the DownloadList move_down method."""

    def setUp(self):
        mocks = [mock.Mock(object_id=i, state=DownloadState.QUEUED) for i in range(3)]
        self.dlist = DownloadList(mocks)  # type: ignore

    def test_move_down(self):
        self.assertTrue(self.dlist.move_down(1))
        self.assertEqual(self.dlist._items_list, [0, 2, 1])

    def test_move_down_already_on_bottom(self):
        self.assertFalse(self.dlist.move_down(2))
        self.assertEqual(self.dlist._items_list, [0, 1, 2])

    def test_move_down_not_exist(self):
        self.assertRaises(ValueError, self.dlist.move_down, 666)


class TestGetItem(unittest.TestCase):

    """Test case for the DownloadList get_item method."""

    def test_get_item(self):
        mocks = [mock.Mock(object_id=i) for i in range(3)]
        dlist = DownloadList(mocks)  # type: ignore

        self.assertEqual(dlist.get_item(0), mocks[0])
        self.assertEqual(dlist.get_item(2), mocks[2])

    def test_get_item_not_exist(self):
        dlist = DownloadList()
        self.assertIsNone(dlist.get_item(0))


class TestGetLength(unittest.TestCase):

    """Test case for the DownloadList __len__ method."""

    def test_get_length(self):
        dlist = DownloadList([mock.Mock(), mock.Mock()])
        self.assertEqual(len(dlist), 2)

    def test_get_length_empty_list(self):
        dlist = DownloadList()
        self.assertEqual(len(dlist), 0)


class TestHasItem(unittest.TestCase):

    """Test case for the DownloadList has_item method."""

    def setUp(self):
        mock_ditem = mock.Mock(object_id=1337)
        self.dlist = DownloadList([mock_ditem])

    def test_has_item_true(self):
        self.assertTrue(self.dlist.has_item(1337))

    def test_has_item_false(self):
        self.assertFalse(self.dlist.has_item(1000))


class TestGetItems(unittest.TestCase):

    """Test case for the DownloadList get_items method."""

    def test_get_items(self):
        mocks = [mock.Mock() for _ in range(3)]
        dlist = DownloadList(mocks)  # type: ignore

        self.assertEqual(dlist.get_items(), mocks)

    def test_get_items_empty_list(self):
        dlist = DownloadList()
        self.assertEqual(dlist.get_items(), [])


class TestClear(unittest.TestCase):

    """Test case for the DownloadList clear method."""

    def test_clear(self):
        dlist = DownloadList([mock.Mock() for _ in range(3)])

        self.assertEqual(len(dlist), 3)
        dlist.clear()
        self.assertEqual(len(dlist), 0)


class TestChangeStage(unittest.TestCase):

    """Test case for the DownloadList change_state method."""

    def setUp(self):
        self.mocks = [
            mock.Mock(object_id=i, state=DownloadState.QUEUED) for i in range(3)
        ]
        self.dlist = DownloadList(self.mocks)  # type: ignore

    def test_change_state(self):
        self.assertTrue(self.dlist.change_state(0, DownloadState.PAUSED))
        self.assertIs(self.mocks[0].state, DownloadState.PAUSED)

    def test_change_state_only_from_the_given_ones(self):
        """The item may have changed in another thread."""
        self.mocks[0].state = DownloadState.PAUSED
        self.assertFalse(
            self.dlist.change_state(0, DownloadState.PREPARING, DownloadState.QUEUED)
        )
        self.assertIs(self.mocks[0].state, DownloadState.PAUSED)

    def test_change_state_id_not_exist(self):
        self.assertRaises(KeyError, self.dlist.change_state, 3, DownloadState.PAUSED)


class TestIndex(unittest.TestCase):

    """Test case for the DownloadList index method."""

    def setUp(self):
        self.mocks = [mock.Mock(object_id=i) for i in range(3)]
        self.dlist = DownloadList(self.mocks)  # type: ignore

    def test_index(self):
        self.assertEqual(self.dlist.index(2), 2)

    def test_index_not_exist(self):
        self.assertEqual(self.dlist.index(3), -1)


class TestSynchronizeDecorator(unittest.TestCase):
    def test_synchronize(self):
        mock_func = mock.Mock()
        mock_lock = mock.MagicMock()

        decorated_func = synchronized(mock_lock)(mock_func)

        self.assertEqual(decorated_func(1, a=2), mock_func.return_value)

        mock_func.assert_called_once_with(1, a=2)
        mock_lock.__enter__.assert_called_once()
        mock_lock.__exit__.assert_called_once()


def main():
    unittest.main()


if __name__ == "__main__":
    main()
